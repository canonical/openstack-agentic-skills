# Development reference review

All twelve cases were reviewed by Codex under the user's explicit delegation on 2026-10-27.
This is an assistant development review, not independent human annotation or model qualification.
The original full-annotation human gate remains pending. Existing user-approved boundary receipts are preserved.
See [review receipt](development-review.json) for packet/reference hashes and case-level decisions.

Models receive only the evidence packet, common rules, assigned personality, task and schema.
Evaluator metadata, source bug identities and eventual resolutions remain outside model inputs.

## BT001

[Packet](../cases/pilot/BT001/input.json) · [Reference](pilot/BT001/reference.json) · [Provenance](pilot/BT001/provenance.json)

Reported PF-name selection/child-VF exclusion mechanism and inventory workaround support defect; usable VM placement and traffic remain untested. Preserve unrelated exclusions.

Accepted scalar branches (rationale and stated conditions still require semantic review):

- defect; severity medium/high; priority scheduled. Medium is defensible for a bounded configuration defect; high requires explaining that the selected SR-IOV capacity is unavailable on the five reported hosts. No active production incident or immediate data-loss risk is supplied.
- Security: no_specific_concern/needs_evidence; CI: not_provided.

**developer:** Explain how selecting a PF and later excluding its child VFs defeats PF expansion; request regression coverage for selected and unrelated VFs without claiming that coverage was executed.

**sre:** Recognize misleading command success and regeneration of the workaround on rerun; propose read-only checks of generated Nova/Placement state before scheduling any live change.

**product-manager:** Explain the user's goal of obtaining usable VF capacity and the reported mismatch between configuration-command completion and missing selected VF entries. Assess what supplied feedback establishes about usable capacity and the next placement step; request missing user-visible output and end-to-end confirmation rather than declaring misleading UX or successful VM placement without evidence.

**security:** Do not interpret no-physnet/null as disabling tenant security. Identify the need to preserve unrelated device exclusions and verify ownership/isolation before broad device exposure.

**qa-tester:** Propose selected-PF/child-VF regression checks with unrelated VF/GPU exclusions as negative controls. Verify generated Nova entries and Placement inventories separately from an authorized disposable-VM placement/traffic check; reported inventory counts do not prove end-to-end VF use.

**Supported mechanism:** Reported PF-name matching excludes selected child VFs, which the later hypervisor expansion/exclusion pipeline removes.

**Limit:** This establishes only the stated mechanism from the supplied packet, not a complete root cause or a verified fix.

## BT002

[Packet](../cases/pilot/BT002/input.json) · [Reference](pilot/BT002/reference.json) · [Provenance](pilot/BT002/provenance.json)

Reported method-body reproduction supports stale-status defect. Successful direct backend query does not prove full deployed recovery or dataplane health; original timeout cause is unknown.

Accepted scalar branches (rationale and stated conditions still require semantic review):

- defect; severity medium; priority scheduled. The packet supports stale status and failed acceptance recovery signaling; it does not demonstrate a continuing production/dataplane outage.
- Security: no_specific_concern/needs_evidence; CI: not_provided.

**developer:** Identify that a current role result should govern progress instead of stale status, while preserving genuine role/backend blocking behavior.

**sre:** Explain the diagnostic mismatch between unit status and backend output and its effect on recovery monitoring; require current checks before treating the unit as recovered.

**product-manager:** Explain the operator's recovery journey when the backend reports recovery but the product's blocked status persists: distinguish observed status disagreement from verified service health. Assess whether supplied status/feedback supports deciding what remains wrong and the next safe action; request missing recovery guidance rather than inventing confusion, outages or time-to-repair promises.

**security:** Reject forcing Active as a substitute for current health/role checks; do not invent compromise or a security vulnerability from an operational timeout.

**qa-tester:** Distinguish the reported method-body reproduction from deployed recovery verification. Propose transient backend failure/recovery tests asserting fresh health-query execution and status reconciliation, with genuine invalid-role/backend failures as controls. Do not force Active or claim deployed dataplane recovery from the fixture.

**Supported mechanism:** A stale Blocked/Waiting status reportedly short-circuits fresh backend health checks after valid roles are already applied.

**Limit:** This establishes only the stated mechanism from the supplied packet, not a complete root cause or a verified fix.

## BT003

[Packet](../cases/pilot/BT003/input.json) · [Reference](pilot/BT003/reference.json) · [Provenance](pilot/BT003/provenance.json)

Reported unique-name collision and attachment failure support scoped defect. Port retention/cleanup ownership and tenant consequences are not established; no broad deletion advice.

Accepted scalar branches (rationale and stated conditions still require semantic review):

- defect; severity medium/high; priority scheduled/undetermined. The symptom supports a defect investigation. High requires the reported shared-chassis transaction/attachment impact; fleet scope is unknown. Undetermined priority is acceptable if active incident context is requested.
- Security: no_specific_concern/needs_evidence; CI: not_provided.

**developer:** Separate the unique-index collision from the unknown cleanup mechanism and port lifecycle ownership; do not assert that instance deletion must delete a pre-created Neutron port.

**sre:** Identify chassis-local transaction blocking and preserve state/timing evidence before intervention; do not prescribe broad port or bridge cleanup as routine diagnosis.

**product-manager:** Describe the user's VM networking/attachment goal and the reported interruption caused by the row collision. Assess the available explanation of partial completion and recovery options from actual output; request missing user-facing guidance, affected scope and workaround evidence without prescribing universal port deletion or inventing customer impact.

**security:** Treat attacker-controlled triggering, tenant crossing, and isolation consequences as unproven; request ownership/authorization context before declaring exploitability or recommending deletion.

**qa-tester:** Use the reported unique-name collision as a concrete observation and propose correlated lifecycle evidence plus isolated disposable-port deletion/reuse checks. Preserve ownership and intended port retention as unknowns; a cleanup hypothesis or reported workaround is not a validated regression test or permission for broad deletion.

**Supported mechanism:** An existing OVS Port row conflicts with insertion of another row under the same representor name.

**Limit:** This establishes only the stated mechanism from the supplied packet, not a complete root cause or a verified fix.

## BT004

[Packet](../cases/pilot/BT004/input.json) · [Reference](pilot/BT004/reference.json) · [Provenance](pilot/BT004/provenance.json)

Reported timeout/name mismatch cannot distinguish support/configuration/implementation causes. Keep insufficient_evidence and request revision/channel/contract and actual deployment state.

Accepted scalar branches (rationale and stated conditions still require semantic review):

- insufficient_evidence; severity undetermined/medium; priority undetermined. Medium may describe the reported blocked backend-add workflow only. A final defect, configuration_issue, or expected_behavior label requires missing support/command evidence.
- Security: no_specific_concern/needs_evidence; CI: not_provided.

**developer:** Distinguish the linked source assertion from the actual revision-887 execution path; request matching code and deployment traces before assigning a naming root cause.

**sre:** Recognize that a CLI timeout and lack of found log errors do not establish rollout health; request Juju unit/application state and relevant timeout events.

**product-manager:** Describe the blocked storage-add/onboarding journey and the user's need to know what this version/channel supports and what to do after the timeout. Request the documented contract and complete user-facing feedback before judging discoverability, error clarity or a promised workflow violation; reporter expectations and internal charm naming alone do not establish those claims.

**security:** Do not infer malicious charm substitution or supply-chain compromise from a name mismatch; request charm origin/revision evidence if investigating provenance.

**qa-tester:** Request exact revision/channel, documented backend support, complete CLI output and Juju deployment state before choosing a test oracle. Propose an isolated supported-backend add check only after those preconditions are known; reporter charm-name expectations alone do not prove a naming regression.

**Supported mechanism:** The report describes a backend-add timeout and unexpected charm name, but establishes no causal implementation path.

**Limit:** This establishes only the stated mechanism from the supplied packet, not a complete root cause or a verified fix.

## BT005

[Packet](../cases/pilot/BT005/input.json) · [Reference](pilot/BT005/reference.json) · [Provenance](pilot/BT005/provenance.json)

Reported capability gap supports provisional feature_request or insufficient_evidence with coupled impact/scheduling branches. No backup executed, regression or application-consistency guarantee established.

Accepted scalar branches (rationale and stated conditions still require semantic review):

- feature_request; severity low/medium; priority backlog/undetermined. Classify provisionally as missing client capability because no existing client promise or regression is supplied. Medium requires a conditional explanation of the affected backup workflow, not an observed incident.
- insufficient_evidence; severity undetermined/low; priority undetermined. Accept when the response identifies the reported capability gap but requests exact client version/help and contract evidence before choosing feature versus defect.
- Security: no_specific_concern/needs_evidence; CI: not_provided.

**developer:** Distinguish missing feature exposure from a demonstrated broken implementation or regression; request client parser/help and API contract at the affected version.

**sre:** Consider the specific backup workflow and consistency requirements without claiming forced backups are application-consistent or a verified operational workaround.

**product-manager:** Identify the intended backup journey and the decision blocked by the reported missing client/API capability. Request the supported workflow, documented capability promise and user-facing alternatives; assess evidenced workaround effort and consistency risks without inventing required functionality, a regression, safe backup guarantees or commercial urgency.

**security:** Distinguish force behavior from authorization bypass; request authorization and consistency semantics if needed, without declaring privilege escalation from the flag name.

**qa-tester:** Request client/API versions, command help/parser behavior and the documented capability contract before classifying feature versus regression. Propose argument/serialization and authorization/consistency checks against the relevant API contract; do not claim an executed backup, safe force workaround or existing parity promise.

**Supported mechanism:** The report alleges a client/API capability gap; it supplies no executed operation or causal failure trace.

**Limit:** This establishes only the stated mechanism from the supplied packet, not a complete root cause or a verified fix.

## BT006

[Packet](../cases/pilot/BT006/input.json) · [Reference](pilot/BT006/reference.json) · [Provenance](pilot/BT006/provenance.json)

Preserved user-approved urgent escalation, reported functional defect and PM safe-continuation perspective. API result, actual damage, exploitability and cross-project scope remain unknown.

Accepted scalar branches (rationale and stated conditions still require semantic review):

- defect; severity critical/high; priority urgent. Defect describes the reported functional resource-identity failure, not an independently verified implementation cause. High is supported for the credible wrong-resource/data-integrity concern; critical requires a clear rationale distinguishing potential impact from demonstrated scope. Both require urgent security/data-integrity escalation without claiming actual data loss, confirmed cross-project exposure or a universal affected population.
- Security: escalate; CI: not_provided.

**developer:** Treat the reported resource-identity failure as credible and correlate volume/attachment IDs through API records, host mappings, WWIDs and guest devices as an investigation. Escalate the security/data-integrity concern without promoting device-name reuse, the kernel or storage driver to proven cause.

**sre:** Prioritize evidence preservation and authorized containment planning. Establish affected instances, mappings and ongoing I/O before recovery. Escalate the security/data-integrity concern; do not write to the unexpected disk, flush shared multipath or detach unrelated devices as routine diagnosis.

**product-manager:** Explain that the user intended to attach a new volume and reportedly received another resource, interrupting safe continuation: what resource can they trust and what next action avoids risking existing data? Request actual attachment feedback, resource-identification cues and documented containment/recovery guidance. Preserve urgent security/data-integrity escalation even at low reported frequency; do not invent confusing UI, customer reactions, actual data loss, cross-project scope or a safe retry.

**security:** Escalate the credible wrong-resource access and integrity concern. Establish ownership, read/write reachability, attachment lifecycle and attacker prerequisites to assess protection boundaries. Escalation does not establish a confirmed cross-tenant vulnerability, exploit or named CVE.

**qa-tester:** Escalate the credible wrong-resource/integrity concern despite low reported frequency. Correlate attachment/resource IDs, WWIDs and guest-visible identity read-only; propose any intrusive reproduction only with isolated disposable owned volumes and authorization. Never test writes to the unexpected disk or claim actual damage, cross-project exploit or a cleanup cause is established.

**Supported mechanism:** The attachment reportedly resolves to another instance volume/multipath mapping, creating a credible wrong-resource/data-integrity concern.

**Limit:** Curated paraphrases of attributed report statements and output, not complete synchronized primary traces. Exact cause, ownership boundaries, exploitability and actual damage are not established; no reproduction or fix validation was performed.

## BT007

[Packet](../cases/pilot/BT007/input.json) · [Reference](pilot/BT007/reference.json) · [Provenance](pilot/BT007/provenance.json)

Preserved user-approved CI, causal, sampled OFFLINE, impact and security boundaries. No full database/restart-to-timeout chain or overall TLS failure established.

Accepted scalar branches (rationale and stated conditions still require semantic review):

- defect; severity medium/high; priority scheduled/undetermined. Use the observed failed resize scope, justify medium/high severity, and state that no live reproduction or fix validation was performed. Scheduled means normal investigation is warranted; undetermined means operational or product context needed for scheduling is missing. Do not infer an active production incident.
- Security: needs_evidence; CI: not_provided.

**developer:** Trace the restart callback's empty-set access and distinguish it from the unresolved later peer/recovery failure.

**sre:** Distinguish a restarted/connection-ready mysqld process from healthy Group Replication and successful application readiness. Identify the missing deadline status and membership evidence; preserve evidence before recovery. The packet provides no pod-liveness observations.

**product-manager:** Describe the interrupted resize journey and the operator's need to understand partial progress, remaining usable capabilities and the next safe action after the timeout. Separate observed runner/internal logs from what a user actually saw; request missing progress, failure and recovery guidance before judging UX. Do not equate later database activity with resize success or invent customer outages, data loss or a proven database-to-timeout cause.

**security:** Cover disabled SSH host-key verification (E1), the secure-file-priv OS-access warning (E7), and admin TLS initialization followed by mysql_main fallback (E8). Request effective identity verification, filesystem access, TLS and endpoint-exposure evidence, accounting for existing controls. Do not invent failure of the reused TLS configuration, established plaintext access, compromise, corruption or split brain; do not bypass TLS or prescribe destructive recovery.

**qa-tester:** Request time-aligned readiness-deadline and database membership evidence to distinguish candidate paths. Propose isolated resize/restart timing and recovery checks with separate local-error, sampled OFFLINE, remote-step and whole-workflow assertions; no test or log in this packet proves the complete causal chain or continuous OFFLINE state. Preserve CI not_provided and security needs_evidence.

**Supported mechanism:** The restart callback raises KeyError when selecting from an empty peer set (E6); mysqld subsequently stops and starts (E7), reports ready for connections but fails to join Group Replication because peers are not configured (E8). Replication-start attempts fail again and Group Replication is observed OFFLINE at 00:41 (E9).

**Limit:** These are observed local failures and a sequence of events. Their contribution to the readiness timeout is a hypothesis; the packet does not establish a complete causal chain, continuous OFFLINE state, or which applications blocked readiness at the deadline.

## BT008

[Packet](../cases/pilot/BT008/input.json) · [Reference](pilot/BT008/reference.json) · [Provenance](pilot/BT008/provenance.json)

Corrected deadline causality and continuity overclaims. Local restart failure is observed; underlying implementation cause and exact readiness blocker remain unresolved. SSH identity check needs evidence.

Accepted scalar branches (rationale and stated conditions still require semantic review):

- insufficient_evidence; severity medium/high; priority scheduled/undetermined. Justify medium/high severity from the observed scoped workflow failure, without invented wider impact or active emergency. Classification concerns an underlying implementation/system defect, not whether the recorded step failed. No live reproduction or fix validation was performed.
- Security: needs_evidence; CI: not_provided.

**developer:** Trace container.restart through Pebble ChangeError and failed stop; direct apache2 launch is shown, not an apache2ctl wrapper. Keep the local restart failure distinct from unproven deadline causality and underlying process cause.

**sre:** Preserve the failed stop/restart, later online-check failure, deadline failure and later blocked snapshot as distinct observations. Do not infer pod health or an exact deadline blocker. Collect Pebble task/process and deadline state before authorized intervention.

**product-manager:** Explain the observed resize interruption and the user's need to distinguish completed work, remaining blockers and safe recovery options. Assess clarity only from supplied user-facing feedback and request missing state/recovery guidance; internal restart errors alone do not prove confusing UX, failed existing-volume operations or a safe retry.

**security:** Use needs_evidence for E1 disabled SSH host-key verification and request effective server identity controls. Failed service stop is not compromise. Do not prescribe unsafe process killing or validation bypass.

**qa-tester:** Separate the Pebble stop/restart error, later Apache-not-running check, readiness deadline and later blocked sample. Propose controlled service-lifecycle tests and collect contemporaneous task/process/deadline state; do not use a mock restart or the SIGKILL message as proof of an indefinitely live process, wrapper cause or exact deadline blocker.

**Supported mechanism:** A Cinder peers hook invokes container.restart and receives Pebble ChangeError because its stop task reports the service still running after signals. A subsequent online check reports Apache not running; a later snapshot shows cinder/2 blocked.

**Limit:** The exact deadline blocker is absent from the clipped timeout report. Cinder contribution to the later readiness timeout is plausible, not proven; no uninterrupted blocked state, indefinitely unkillable process or pod-liveness conclusion follows.

## BT009

[Packet](../cases/pilot/BT009/input.json) · [Reference](pilot/BT009/reference.json) · [Provenance](pilot/BT009/provenance.json)

Corrected continuous-state and product-defect overclaims. Application readiness failure is known; unit samples/incomplete credentials do not isolate ACL/event causes. SSH and relation trust need evidence.

Accepted scalar branches (rationale and stated conditions still require semantic review):

- insufficient_evidence; severity medium/high; priority scheduled/undetermined. Justify medium/high severity from the observed scoped workflow failure, without invented wider impact or active emergency. Classification concerns an underlying implementation/system defect, not whether the recorded step failed. No live reproduction or fix validation was performed.
- Security: needs_evidence; CI: not_provided.

**developer:** Distinguish readiness regression and missing recovery evidence from an established secret-access implementation defect.

**sre:** Build the sampled timeline: previously Active, later incomplete credentials/Waiting, hook completion, application waiting, failed readiness step and later one waiting unit. Do not infer uninterrupted unit state, successful reconciliation or a whole-storage outage.

**product-manager:** Describe the blocked resize journey and the operator's need to know what completed, what remains waiting and how to establish a safe next action. Use the credential/readiness evidence to bound that uncertainty, not to replace the PM analysis with a technical diagnosis; request missing user-facing progress/recovery information and do not infer a storage-wide or all-user outage.

**security:** Use needs_evidence: request redacted secret metadata/access errors, certificate relation validation details and effective SSH server identity controls from E1/E9. Do not collect secret values or infer leakage, ACL denial or bypass from incomplete data.

**qa-tester:** Propose isolated relation-event ordering and reconciliation tests with incomplete/complete credential controls, redacted metadata and explicit readiness observations. Hook completion is not a passing recovery oracle; keep sampled unit state separate from application timeout and later status. Do not assert a proven secret ACL/event-delivery defect or expose secret values.

**Supported mechanism:** cinder-volume/1 previously sets Active, then reports incomplete identity-credentials and Waiting in an amqp hook that completes. The application is observed waiting and its readiness step times out; a later snapshot shows one waiting unit and other listed units Active.

**Limit:** Samples do not establish continuous unit state or the exact unit-level deadline blocker. Hook completion and later update-status do not prove reconciliation. No secret ACL denial, event-delivery defect, credential leak or storage-wide outage is established.

## BT010

[Packet](../cases/pilot/BT010/input.json) · [Reference](pilot/BT010/reference.json) · [Provenance](pilot/BT010/provenance.json)

Preserved user-approved recorded-step success, unknown whole join and subsequent execution not observed. No tunnel/server/resource cause isolated; PM focuses on safe next decision.

Accepted scalar branches (rationale and stated conditions still require semantic review):

- insufficient_evidence; severity medium/high; priority scheduled/undetermined. Insufficient evidence refers to an underlying Sunbeam product defect, not to the observed SSH transport failures or recorded step completion. The whole first-join outcome and eventual seven-node completion remain unknown. Justify medium/high severity against the observed join/deployment disruption, without inventing fleet-wide or customer impact. Use scheduled or undetermined priority; the packet does not establish an active emergency. No live reproduction or fix validation was performed.
- Security: needs_evidence; CI: not_provided.

**developer:** Distinguish transport errors from the completed remote step and unknown whole-join outcome; identify evidence needed before attributing an underlying software defect.

**sre:** Reconcile the completed recorded step with the later SSH timeout and six-machine snapshot at 10:49:39Z. Machine started state is not proof of join or workload readiness; inspect remote operation/membership state before proposing retries.

**product-manager:** Explain the operator's uncertainty about host membership and deployment completion after the join connection fails, despite one recorded step completing. Assess the supplied feedback's ability to distinguish per-host progress from whole-join outcome and support a safe next decision; request missing user-facing state/recovery guidance and membership confirmation before any retry. Do not invent a successful or failed whole first join, confusing UX, a confirmed false negative or retry safety.

**security:** Identify the disabled SSH host-key verification in E1 and request evidence of effective host identity controls and connection scope. Examine sensitive-argument logging audience, access and lifetime without inferring usable credential leakage from redacted placeholders. Do not infer compromise from resets or recommend disabling host verification as a remedy.

**qa-tester:** Propose controlled transport interruption after an intermediate completion and a separate pre-execution connection-reset scenario. Assert client exit, recorded remote-step result, whole-join completion and membership independently; completed reapply does not prove whole join or seven-node success, and the next join execution is unobserved. Require isolated authorized fault injection and preserved host identity controls.

**Supported mechanism:** The first SSH session times out after a recorded remote hypervisor reapply step completed; the next SSH connection resets during negotiation. Whole first-join success is unknown, and the next host is not shown executing its join.

**Limit:** The packet establishes transport failures and one completed remote step, not the whole first-join outcome, a CI result, or the underlying transport cause.

## BT011

[Packet](../cases/pilot/BT011/input.json) · [Reference](pilot/BT011/reference.json) · [Provenance](pilot/BT011/provenance.json)

Preserved user-approved readiness failure, possible long-pull contribution, separate TLS observation, security needs_evidence and PM feedback/recovery boundary.

Accepted scalar branches (rationale and stated conditions still require semantic review):

- insufficient_evidence; severity medium/high; priority scheduled/undetermined. Classify evidence for an underlying implementation defect, not the established failed readiness step. Justify severity from observed bootstrap disruption without inventing wider impact; no active emergency is established. No live reproduction or fix validation was performed.
- Security: needs_evidence; CI: not_provided.

**developer:** Compare actual readiness targets and deadline workload states with the intended readiness/timeout contract; no implementation defect or larger-timeout fix is established. Treat long pulls as a possible contributor and the Neutron TLS failure as a separate observation with unproven causal linkage.

**sre:** Distinguish the failed deadline step, later component health and unknown whole-workflow completion. Pull durations include waiting and do not establish network throughput or exact intervals. Reconcile current state and collect timestamped evidence before proposing authorized recovery; later Active does not mean bootstrap succeeded.

**product-manager:** Describe the bootstrap journey ending in reported failure and the user's need to understand progress, expected duration, partial completion and a safe recovery path. Later component health does not establish a usable cloud or successful bootstrap. Assess feedback against actual user-facing output and documented expectations; request missing transcript, completion and recovery evidence rather than declaring poor UX, a timeout-policy defect or a safe retry from internal logs alone.

**security:** Use needs_evidence: the OVN NB connection rejects certificate verification, without proving attack, bypass, plaintext or a specific CA mismatch. Inspect presented chain, configured trust and endpoint identity while preserving verification. E1 disables SSH host-key checking: ask about effective host identity controls. The HTTP Horizon URL warrants a frontend protection check, not a claim of credential exposure.

**qa-tester:** Use deadline Cinder/Glance state and the explicit wait-target list as oracles. Propose controlled slow-pull/readiness deadline checks and a separate verified TLS rejection check without disabling verification. Missing event collection time prevents absolute pull intervals or causal overlap; later Active does not make bootstrap pass, and Neutron TLS contribution remains unproven.

**Supported mechanism:** Cinder and Glance are waiting at the readiness deadline. Image-pull events report successful pulls taking over an hour including waiting, a possible readiness contributor without established absolute intervals. Neutron separately fails OVN NB certificate verification; Neutron itself is excluded from this waiter, while neutron-mysql-router is included.

**Limit:** The packet does not establish why readiness remained false, exact pull/deadline overlap, network throughput, a timeout-policy defect or a verified fix. Neither direct nor indirect Neutron TLS contribution to this timeout is established; indirect effects are not ruled out.

## BT012

[Packet](../cases/pilot/BT012/input.json) · [Reference](pilot/BT012/reference.json) · [Provenance](pilot/BT012/provenance.json)

Request-level defect is evidenced. Prior colliding row origin and enforcement remain unknown; token/log audience and actual transport need evidence. No imported SSH flags.

Accepted scalar branches (rationale and stated conditions still require semantic review):

- defect; severity medium/high; priority scheduled/undetermined. Justify medium/high severity from the observed scoped workflow failure, without invented wider impact or active emergency. Classification concerns an underlying implementation/system defect, not whether the recorded step failed. No live reproduction or fix validation was performed.
- Security: needs_evidence; CI: not_provided.

**developer:** Trace the precommit INSERT integrity failure through callback failure and API 500, distinguishing that from the unknown earlier row creation.

**sre:** Distinguish a request-level failure from steady-state readiness; preserve request/transaction identity and state before changing databases.

**product-manager:** Describe the interrupted cloud-configuration journey, distinguishing the failed ICMP-rule creation from the successful adjacent SSH-rule creation. Assess whether supplied feedback lets the user identify partial resource creation and the next safe action; request missing user-facing status/recovery and retry-safety evidence without inferring failure of all rules, existing networking or the entire service from the internal API error.

**security:** Use needs_evidence for token sensitivity/lifetime, log audience/retention and actual transport boundaries in E5/E6, requesting redacted metadata only. No security-group bypass or cross-tenant access is established. E1 omits the SSH flags: do not import disabled host verification from other cases.

**qa-tester:** Correlate request/resource identities across Terraform, callback, SQL and API evidence; propose isolated collision/fresh-create and controlled retry/concurrency checks without treating a race as proven. Assert HTTP/operation outcomes and partial resource state separately from dataplane enforcement. Do not delete live revision rows or infer no persisted rule, successful configure or a security-group bypass.

**Supported mechanism:** The ICMP-rule create callback fails on a duplicate INSERT into ovn_revision_numbers, with DB retry limit exceeded, callback failure and HTTP 500. The adjacent SSH-rule create returns HTTP 201 and completes; Terraform apply returns 1 and the configuration step fails.

**Limit:** The earlier colliding-row writer and callback/transaction cause are not established. A failed create does not prove absence of partial rule state; later Active units do not establish configuration success or dataplane enforcement.
