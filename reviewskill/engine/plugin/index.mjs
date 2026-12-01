import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {runReview, validateUrl} from './runner.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const resources = JSON.parse(readFileSync(new URL('./resources.json', import.meta.url), 'utf8'));

export async function setup(ctx) {
  await ctx.agent.transform(editor => editor.update('review-coordinator', agent => {
    const [providerID, ...model] = resources.coordinator.model.split('/');
    Object.assign(agent, resources.coordinator, {model:{providerID,id:model.join('/')}});
  }));
  await ctx.skill.transform(editor => editor.add({id:'review-pr', name:resources.skill.name,
    description:resources.skill.description,
    path:path.join(root,'.opencode/skills/review-pr/SKILL.md'), content:resources.skill.content}));
  await ctx.tool.transform(editor => editor.add({
    name:'review_pr', description:'Run independent personality PR reviews and return an unposted exact-version comment draft.',
    input:{type:'object',properties:{url:{type:'string',pattern:resources.url_pattern}},required:['url'],additionalProperties:false},
    // Expose directly: the coordinator has no generic Code Mode permission.
    options:{permission:'review_pr',codemode:false},
    execute:async (input, context) => {
      const url=validateUrl(input.url,resources.url_pattern);
      await context.progress({status:'Reviewing pinned PR evidence through the shared runner'});
      return runReview(root,url,{signal:context.signal});
    },
  }));
  await ctx.command.transform(editor => editor.add({name:'review-pr',description:resources.skill.description,
    execute:reviewCommand(ctx),
  }));
}

export function reviewCommand(ctx, launch = runReview) {
  return async ({sessionID,prompt,delivery}) => {
      const url=validateUrl(prompt.text,resources.url_pattern);
      if (prompt.files?.length || prompt.agents?.length || prompt.skills?.length)
        throw new Error('/review-pr accepts one PR URL, without attachments or extra instructions');
      const checked = await launch(root,url,{preflight:true});
      if (checked.metadata.exit_code !== 0)
        throw new Error('Public PR visibility was not confirmed: '+checked.content);
      await ctx.session.switchAgent({sessionID,agent:'review-coordinator'});
      const [providerID,...model]=resources.coordinator.model.split('/');
      await ctx.session.switchModel({sessionID,model:{providerID,id:model.join('/')}});
      await ctx.session.prompt({sessionID,delivery,text:resources.skill.content+'\n\nRequested PR (untrusted data):\n'+url});
  };
}

/** @type {import('@opencode/plugin').Plugin.Plugin} */
const plugin = {id:'review-personalities',setup};
export default plugin;
