# openstack-agentic-skills

A collection of GitHub Copilot agent skills for OpenStack / Sunbeam development workflows.

## Skills

| Skill | Description |
|---|---|
| [cinder-spec-generator](cinder-spec-generator/SKILL.md) | Extracts oslo.config options from Cinder volume driver source and generates driver-spec YAML files for sunbeam-cinder-factory |
| [diagnose-sunbeam](diagnose-sunbeam/SKILL.md) | Diagnoses failed Sunbeam CI runs by analyzing sosreport tarballs, juju status files, and sunbeam CLI logs for multi-node OpenStack deployment failures on Canonical K8s |
| [openstack-skillwriting](openstack-skillwriting/SKILL.md) | Authors, reviews, and validates agent `SKILL.md` files following the Skill Authoring Guide (focused scope, triggerable description, compact main file, progressive disclosure, deterministic scripts, runtime validation, eval prompts) |
| [lxd](lxd/SKILL.md) | Workflows for LXD containers and VMs: launching Ubuntu instances, mounting host directories and storage volumes, defining reusable profiles and networks, and avoiding common automation hangs |
| [plot-fio-results](plot-fio-results/README.md) | Generates a 4-panel matplotlib chart (throughput, IOPS, latency, scaling efficiency) from rally-ci-churn fio benchmark result files |
| [reviewskill](reviewskill/SKILL.md) | Reviews working trees, branches, PRs and repositories with nine rubrics; optionally runs independent personality assessments for GitHub PRs |
| [sunbeam-networking](sunbeam-networking/SKILL.md) | Lab networking knowledge for Sunbeam/OpenStack: NICs, bonds, fabrics, VLANs, MAAS interface configuration, Juju space mapping, and onboarding guidance |
| [ubuntu-packaging](ubuntu-packaging/SKILL.md) | Prepares and validates existing Ubuntu source-package changes, including merges and SRUs, with native artifact, dependency and evidence checks |
| [ubuntu-packaging-review](ubuntu-packaging-review/SKILL.md) | Independently reviews Ubuntu source-package changes and validation claims without modifying packages |

## Code reviews

`reviewskill/` contains the standard packet workflow and the optional personality
review engine. Copy or symlink the whole skill directory to install both paths.
Ordinary reviews do not require the engine's Python dependencies or provider setup.

Development assets are outside the installed skill:

- [evaluations/reviewskill](evaluations/reviewskill/README.md): benchmark cases,
  references, scoring tools and optional Promptfoo dependencies.
- `tests/reviewskill/`: runtime, evaluation and plugin regression tests.

See [personality review usage](reviewskill/references/personality-reviews.md) and
[engine setup](reviewskill/engine/README.md). The optional plugin remains unpublished.

## OpenCode Install

### Quick

The fastest way is to tell OpenCode:

```
Clone https://github.com/canonical/openstack-agentic-skills to ~/.config/opencode/openstack-agentic-skills, then create directory ~/.config/opencode/plugins, then symlink ~/.config/opencode/openstack-agentic-skills to ~/.config/opencode/skills/openstack-agentic-skills, then restart opencode.
```

### Manual

1. Create directories

```
mkdir -p ~/.config/opencode
mkdir -p ~/.config/opencode/skills
```

2. Clone openstack-agentic-skills

``` sh
cd ~/.config/opencode
git clone https://github.com/canonical/openstack-agentic-skills
```

3. Create skills symlink

```
ln -s ~/.config/opencode/openstack-agentic-skills ~/.config/opencode/skills/openstack-agentic-skills
```

4. Restart OpenCode

5. Verify installation running `opencode` and executing the command `/skills`.

---

## cinder-spec-generator

### Configuration

1. **Copy the skill into your project's agent skills directory:**

   ```bash
   cp -r cinder-spec-generator /path/to/your/project/.agents/skills/
   ```

2. **Register the skill** by referencing it in your VS Code Copilot configuration (`.github/copilot-instructions.md` or workspace `.vscode/settings.json`), or place the skill directory under `.agents/skills/` in the target repository so Copilot picks it up automatically.

3. **Install the Python dependency:**

   ```bash
   pip install pyyaml
   ```

4. **Ensure a Cinder source tree is accessible** (default expected location: `../cinder` relative to your working repo).

### Usage

Invoke the skill via Copilot chat by describing what you want, e.g.:

> *"Generate a driver spec for the Pure Storage Cinder driver"*

See [cinder-spec-generator/SKILL.md](cinder-spec-generator/SKILL.md) for the full workflow, all options, and reference material.

---

## lxd

Symlink the skill into your agent skills directory:

```bash
mkdir -p /path/to/your/project/.agents/skills
ln -s /path/to/openstack-agentic-skills/lxd /path/to/your/project/.agents/skills/lxd
```

Ensure LXD is available and the current user can run `lxc`:

```bash
lxc info
lxc image info ubuntu:26.04
```

The skill covers LXD container and VM launch patterns, readiness checks, host mounts, VM storage volumes, reusable profiles, managed bridge networks, and automation hang troubleshooting.

Validate from the `lxd` skill directory:

```bash
./tests/smoke.sh
```

See [lxd/SKILL.md](lxd/SKILL.md) for details.

---

## Ubuntu packaging skills

Install `ubuntu-packaging` and `ubuntu-packaging-review` together: the review skill uses the implementation skill's shared references and read-only helpers. They use standard `SKILL.md` files and Python/native-tool CLIs, with no agent-specific API requirement.

For project-local OpenCode use, create both sibling links, replacing the paths with your checkout locations:

```sh
mkdir -p /path/to/packaging-workspace/.opencode/skills
ln -s /path/to/openstack-agentic-skills/ubuntu-packaging /path/to/packaging-workspace/.opencode/skills/ubuntu-packaging
ln -s /path/to/openstack-agentic-skills/ubuntu-packaging-review /path/to/packaging-workspace/.opencode/skills/ubuntu-packaging-review
cd /path/to/packaging-workspace
opencode debug skill
```

Both names should appear in the discovery output. Follow packaging-workspace guidance; an `AGENTS.md` shipped in upstream source does not govern the packaging task.

See [helper prerequisites and verification boundaries](ubuntu-packaging/references/validation-helpers.md). Run the native helper tests from this repository's root:

```sh
python3 -m unittest discover -s ubuntu-packaging/tests -v
```

## Contributing

Contributions are welcome — feel free to open a pull request with new skills or improvements to existing ones.
