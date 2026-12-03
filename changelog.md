# Changelog

Delta history for the memory protocol. Each entry documents what changed and
why, while `STRUCTURE.md` and `RULES.md` describe only the current model and
current mandatory behavior.

## 2026-12-03T16:24:29-05:00 - a bridged host's delivery stamp is transport, not a request field

The 2026-12-01 change stamped `pi_delivery` onto every event a bridged host
sends, so the receipts credit only delivered reads, but `memory_update`
validates that event as its request and did not list the stamp among its
transport fields. Every `memory_update` from a Pi-hosted session was therefore
refused as `bad-request: unknown request fields: pi_delivery` before anything
ran. The stamp is now transport metadata beside `session_id` and `budget_ms`,
outside the audited intent, and the hook always sets it from the trusted
`--bridge-results` invocation, so a value sent in the tool parameters never
survives. A bridged-invocation test covers the path the unbridged suite could
not reach.

## 2026-12-01T22:29:27-05:00 - credit evidence only for what was delivered

Four gates credited a call instead of its evidence. A Pi read was complete when
the tool was called, so a truncated or paged result satisfied the requirement;
the shared tree was credited before the lister ran, so a call that produced
nothing unlocked it; a publication that pushed and then failed its attestation
came back as a retry-style conflict, inviting the same text twice; and a commit
that selects the working tree could publish a staging temporary a killed write
left beside its leaf.

A read record is now a coverage - one-based inclusive ranges merged per source
and keyed by the digest of its bytes - credited only when the union reaches the
file's last line. The tree is credited only from the `TreeRead` a bridge sends
after a listing it delivered, carrying the digest that listing's own header
states, and the denial names the lister and `rm_tree_exec` instead of shell
fallbacks. A published commit whose attestation failed is reported with its
SHA and asked to be inspected, never to be re-run. A pathless commit refuses an
untracked staging temporary by name and leaves unrelated tracked names alone.
Shell segments are now split where the shell splits them, so a git call on the
next line of a multi-line command is seen, and one call may push once.

## 2026-11-27T09:53:15-05:00 - record only the text an edit removed

The paired log recorded every line that the line alignment left unmatched, so
any change of line breaks filed surviving text as displaced state: an insertion
in the middle of a line filed that line, and a rewrapped paragraph filed the
whole paragraph. A line is now displaced only when the line alignment leaves it
unmatched, one of its words was deleted or replaced - or text was inserted
inside it at a point that does not end a sentence - and its words no longer
appear contiguously in the new body.

Three consequences are deliberate. An insertion after a sentence end, or at a
line boundary, is not recorded, because it adds a statement rather than
altering one. A line whose text survives inside another line is not recorded,
which extends the earlier rule from an identical line to the same text. And
whole sentences added after an existing sentence are not recorded even when
they contradict it. In each case the old text is still in the body.

## 2026-11-27T01:13:06-05:00 - remove mandatory-context compactness requirements

The owner requested removal of conventions restricting context usage.
`RULES.md` no longer requires itself or mandatory conventions to be concise,
and `STRUCTURE.md` no longer requires the operational checklist to remain
compact. Operational completeness, non-duplication, and the separation of
rules from rationale and history remain binding.

The displaced `RULES.md` mandate was:

> **Compactness is mandatory.** Keep this file short. New or changed rules must
> be concise, action-oriented, non-duplicative, and operationally complete.
> Consolidate existing rules when possible; put rationale, examples, and history
> in `STRUCTURE.md`, `changelog.md`, or on-demand memory instead.

Rule 6 formerly required standing behavior to belong in "concise,
operationally complete **Mandatory conventions**". `STRUCTURE.md` described
`RULES.md` as "compact mandatory operational rules for every memory task" and
required:

> Keep these roles distinct. `RULES.md` must remain intentionally compact; move
> explanation, examples, and historical rationale to the appropriate non-mandatory
> document instead of expanding the routine checklist.

These requirements are superseded, not relocated into another active rule.

## 2026-11-23T17:30:14-05:00 - a fixture's read-only Git objects no longer fail cleanup

The deleted-parent integration fixtures registered a bare `shutil.rmtree`
cleanup, and Git writes its loose objects read-only, so on Windows the three
errored in cleanup after their bodies had passed: `WinError 5` on a
`.git/objects` file, and the fixture directory stayed behind. The fixture now
hands its directory to `tempfile.TemporaryDirectory`, whose removal clears the
read-only bit and still raises on a genuine failure; no test body changed.

## 2026-11-22T16:04:23-05:00 - publish removed memory pairs from absent directories

Deleted memory paths resolve their enclosing repository even when their
parent directories are absent. Commit publication accepts a deleted leaf
with its paired log included, while surviving leaves still require their
counterparts.

## 2026-11-22T09:14:00-05:00 - a leaf's attachment material is not its own leaf

The commit operation counted every Markdown file outside `log/` as a leaf, so
editing a node's recorded script documentation was refused with
`missing-counterpart` for a log the structure never asks for: `STRUCTURE.md`
gives the attachment directory no memory identity and routes its history to the
leaf that owns it. A path with an ancestor directory whose sibling carries a
leaf's stem is now that leaf's material at whatever depth it sits, and the
ownership is read from what HEAD holds as well, so a leaf retired by the same
commit still identifies its directory. A hand deletion of a leaf that would
leave that material behind is refused as `retire-required`, because `retire`
removes the two together, and an ownership question Git will not answer is an
`unreadable-target` refusal instead of a guess.

## 2026-11-21T20:16:43-05:00 - a target holding the planned bytes is not replaced

The commit operation materialized every dirty path by writing a temporary
file beside it and replacing the target, so publishing bytes that were
already on disk failed wherever the host refuses that replacement for the
target name - Windows refuses it for some shell scripts while still letting
their owner write them in place. The applied write now reads the target and
leaves it alone when it holds exactly the planned bytes; a target whose bytes
differ still takes the same atomic replace, so no other path's write changes.

## 2026-11-19T15:39:45-05:00 - no test creates a link

The suite's alias fixtures built symlinks on the host, so a host that refuses
the privilege skipped them and the two properties - a lister that records an
alias without descending through it, and a capture that treats an entry
reporting itself as an alias as a change - went unproven exactly where the
memory tree runs. Both cases now hand in the answer they need: the lister is
driven with `Path.is_symlink` and `os.readlink` answering for one entry, and
the capture with an entry that reports itself as an alias, while the install
case keeps its simulated links on every platform instead of branching on
`os.name`. `tests/link_guard.py` reads the tests as a syntax tree and fails
the suite if any test source creates a symlink, junction, or other reparse
point, so a fixture needing that privilege cannot come back.

## 2026-11-18T21:42:00-05:00 - a commit without a path reaches the hook on Pi

`memory_update`'s Pi schema declared `path` required while its description
offered it as optional for `commit`, so the harness refused a pathless commit
(`path: missing`) before the hook ran, and publishing every dirty path took a
`path: ""` the tool never documented. The schema now marks `path` optional and
says it is required for every other operation, and the hook owns that rule
once: an operation that resolves a `path` and receives none is a `bad-request`
naming the operation, where it used to resolve to the agent home and come back
as `outside-memory`, a refusal about a path the writer never named. `commit`
still publishes every dirty path when `path` is omitted, and no operation
accepts an input it did not accept before.

## 2026-11-18T21:03:08-05:00 - a memory update asks for the audit, not its transcript

`memory_update` no longer takes a `checklist`. A change is applied once the
request carries `conventions_audited: true`, the writer's acknowledgement that
it audited the change against every governing convention itself; without it the
call is refused as `convention-audit-unacknowledged`, writes nothing, and hands
back the computed change, the commit message with its measured facts, and the
governing documents.

The checklist enumerated every numbered rule and *Mandatory conventions* bullet
and required one assessment per entry, bound to a `plan_digest` and a
`documents_digest`, plus a separation in compliance order. It could prove only
that every entry was answered and bound, never that the answers were true, so
the bookkeeping cost the writer a structured transcript without checking the
judgement it stood for. The acknowledgement says plainly what the gate can
know: the writer's statement, taken as given, not verified and not recorded.

`rm_conventions` and its enumeration are removed, with every `checklist-*`
refusal, the plan payload and digest that bound a checklist to a preview, and
the text, digest and kind the source capture kept only for enumeration. The
checks within one call stay: the plan is recorded twice and must match, and the
captured governing documents must be unchanged before anything is written
(`stale-draft`, `stale-documents`). A call that still sends `checklist` is a
`bad-request`.

This changes only the hook layer. It does not change the memory tree or
canonical operational rules, so no `Structure-Version` migration is required.

## 2026-11-17T20:07:00-05:00 - a declared escape reaches through a closed receipt

Two prerequisite gates can close on one session at once: agent-comms owes an
acknowledgement, root memory owes its conventions, and each gate's way in was
the other's blocked tool. The convention receipt is now skipped for a call the
session's registrations declare as an escape, so the tools an acknowledgement
needs stay reachable while a different prerequisite is unmet.

`pre_memory`'s registration publishes
`annotations.piGateEscape = { version: 1, admits: ["pre_memory", "read",
"rm_tree_exec"] }` - the tool that starts the acknowledgement, the `read` each
source needs, and the bounded `rm_tree_exec` listing the shared structure
needs. The bridge decodes the union of the live declarations with
`ToolGateEscapes` (own properties only; an unknown version, a malformed
declaration and an unreadable registry admit nothing) and sends the verdict as
the top-level `pi_gate_escape` of its `PreToolUse` body. The model's own tool
input is never consulted for it.

`EventDispatcher.handle_pretool` trusts that field for the `pi` adapter alone
and only when it is exactly `true`, and replaces nothing else: the subagent
restriction, the malformed-control restriction, the acquisition recording and
the push lint all still run, so an escape skips the convention receipt and
nothing more. It acknowledges nothing - the session still owes every source
read - and it opens no path `MutationScanner` did not already classify.

## 2026-11-14T20:41:49-05:00 - a message is measured in the assessment, not after publication

`memory_update` now refuses a commit message that breaks the *mechanical*
message convention before the mutation writes, when the plan publishes into a
Git-backed shared root, and shows that message in the checklist payload it
hands back with its own numbers: `commit_message` beside `message_facts` -
subject width, which body lines are nonblank and how many, the body limit,
whether a trailer block was established and what it parsed to. The preview
exposes the message already bound into the plan digest; checklist validation
does not establish the quality of the agent's assessment.

The failure this closes is one of ownership. The convention's numeric limit -
a body of at most ten nonblank lines before the trailer block - lived only in a
manual script that an agent was told to run before pushing; nothing ran it, and
a thirteen-line report was published by a publisher whose lint counted columns
and trailers but not lines. The automatic publication path now enforces the
body limit through `rm_lint.MessageLint`, which already owned the block
boundary, so the count sits where the message is committed. `PushLint`
inherits the check by applying the same lint to the commits a push would add.
A message that states no subject is refused there too.

Nothing here judges what a body line says. "Least an expert reader needs" and
"not the diff's own implementation detail" remain the writer's judgement
against the written convention, exercised on the message the payload prints;
the lint owns only what can be counted, and a finding it raises is corrected
rather than argued with.

Before pushing, the publisher reads the message back out of the commit Git is
about to publish, compares it with the submitted one and lints it again
(`publish-message`), because a commit object is not the payload that was
assessed. A rejected push is no longer replayed onto the moved tip: replaying
would publish under an assessment made against the tip it left, so the commit
stays local and the update has to be assessed again. The message is measured
in the repository the plan will commit in, and only when the plan publishes
into it: an update that leaves Git out of publication runs no executable.

## 2026-11-13T23:11:46-05:00 - a memory update separates and ranks its conventions

`memory_update`'s checklist now carries a `separation` beside its assessments:
every enumerated convention listed exactly once under `significant`, in
compliance priority order, or under `not_applicable`. The checklist proved that
each convention was answered, never which of them the update actually rested
on or which was satisfied first, so the gate requires that judgement in writing
before the write is applied.

A missing separation is `checklist-separation-missing`; a malformed object,
list or reference is `checklist-separation-invalid`; a duplicate, overlap,
unknown or omitted convention is `checklist-separation-coverage`; and a
classification that contradicts its assessment is
`checklist-separation-mismatch`. The declaration is required, not verified: the
hook cannot observe the order the agent worked in, and the separation is
discarded with the checklist rather than recorded.

## 2026-11-13T01:33:00-05:00 - no reminder at the settle boundary

Pi's bridge registers no `agent_before_settle` handler and the hook answers
no `ConventionReminder` event, so a finished run settles exactly where the
model ended it. The reminder was a second conventions voice: it restated, at
the end of every run, an order of work the admission gate and the task text
already give, it was re-injected on each settle, and it was the only text
the bridge added to a completed run - so a host that kept showing it had no
way to turn it off. Turn-end checking is the PreToolUse gate's job alone: a
run that breaks a convention is refused at the tool call, not reminded
after it.

The generation state that fed the reminder - an ordinary-input generation
and its claim, plus the fork suppression that cleared it - goes with it, as
does the `input` registration that opened a generation mid-run.

## 2026-11-12T22:10:00-05:00 - the checklist replaces the reading-and-audit envelope

`memory_update` no longer takes `readings` and `audit`. It takes one `checklist`
of `{source, ordinal, status, reasoning}` entries, bound to the same
`plan_digest` and `documents_digest`, and one entry per convention the hook
itself enumerates.

The two read envelopes were doing one job badly. A refusal had to render every
required source with the digest its bytes held so the writer could declare it
had read them, and the hook then compared the declaration with its own reads and
consumed the reads so a retry could not replay them - a receipt protocol whose
only product was a claim that could not be checked. The refusal now lists the
conventions themselves, each with its source and ordinal, so the writer assesses
what it is asked about instead of re-reading documents to build a list the hook
already had. Nothing is recorded: the `memory-audits` store, its admitted
readings and its admitted audit are gone, and the read inventory the gate
needed to compare them is no longer kept.

The checks keep their order, stated as the order of the news. A checklist bound
to another plan or another document set is stale whatever it assessed, so the
two digests are compared first and reported before any other conflict; then any
declared violation, named by source and ordinal with generic correction
guidance; then coverage, exactly once per enumerated convention and with
nothing left over. Reporting "one convention unassessed"
to a writer whose conventions had changed underneath it was the misleading
order, and it is what a mid-update convention exposed.

Nothing the caller submitted is repeated back. An unsupported envelope key is
refused as such rather than named, a violation on a convention the hook did not
enumerate is a coverage refusal, and the reasoning and fix of every entry are
read and dropped. The checklist is also released before anything is written:
the mutation is planned and assessed, its checklist reference is dropped, and
only the change it assessed is applied, so no write is bound to the text of its
own assessment.

The enumeration is conservative. A document with more than one *Mandatory
conventions* section, a numbered rule that states nothing, a rule number out of
sequence, an unclosed code fence and content that belongs to no convention are
each a refusal rather than a silent omission, and one path captured under two
different source kinds refuses too, since its conventions would otherwise be
enumerated twice or not at all. Sources that state no convention region -
memories, `STRUCTURE.md`, leaves - contribute no entry and no artificial one.

The schema carries no nullable field any more, so the `Type.Null()` union the
previous entry added is gone with the digest that needed it, and `ordinal` is a
`Type.Integer`. The host contract test now pins every `Type.<name>` the
extension names against the host TypeBox entry's exports instead of checking one
union and one rejected literal: `Integer` is the constructor the old check would
not have covered, and a missing one aborts registration for the whole bridge
exactly as the nullable literal did. A non-string `status` is refused as a shape
error rather than reaching a comparison that would raise.

## 2026-11-12T17:40:00-05:00 - a nullable reading digest registers with the null schema

`memory_update`'s `readings` schema spelled an absent source's digest as
`Type.Literal(null)`. The host's TypeBox rejects a null literal with `Invalid
Literal value` while the tool is being registered, and that exception aborts
registration for the whole bridge, so the session ran with no `memory_update`,
no `pre_memory`, no `rm_tree_exec`, and no `tool_call` handler at all: every
memory write went ungated instead of being checked. The schema now expresses
the same union with `Type.Null()`, which describes the nullable digest without
an unrepresentable literal.

Registration failures are now caught by the suite rather than by a session.
The package test's TypeBox stand-in refuses unsupported literal values, as the
host does, so a schema that throws at registration fails the bridge test. A
second test records the two halves of the host contract together, the union it
accepts and the literal it rejects, against the TypeBox entry named by
`AGENT_MEM_STRUCT_TEST_TYPEBOX`, so release validation checks the active host
rather than guessing one from a path, and a run without that variable skips the
check instead of claiming it.

## 2026-11-12T13:17:00-05:00 - the session identity comes from the handler context

A bridge that registers after the session started - a resumed session, or a
reload that replaces the extension - now takes the live session id from the
context the host hands each handler, the same context the bridge already reads
the session branch from. The api object `register` receives carries no session
manager, so the previous attempt resolved there, missed the live session id,
and answered from the environment fallback. A hosted run sets that variable, but
a plain CLI run may not, and the identity a hook receives must be the session's
own for its receipts and audit gate to match the session they were recorded
for.

Resolution happens once per bridge, from the latest context seen by
`session_start`, `before_agent_start`, `tool_call`, `input` or a settle, and
only a bridge that has seen no context falls back to the api object, then to
`PI_SESSION_ID`. A new bridge test registers with no `session_start` and no api
identity and asserts the id the hook receives.

## 2026-11-12T11:05:00-05:00 - the session identity survives a late extension load

A bridge that registers after the session started - a resumed session, or a
reload that replaces the extension - now resolves the live session id when a
hook first needs it instead of sending the empty label it was constructed with.
The conventions receipt and the audit gate are keyed by that id, so an empty
one refused every memory write before the writer's audit could run, and a
resumed session could not record that it had read its sources at all.

The id still comes from `sessionManager.getSessionId()` with `PI_SESSION_ID` as
the fallback, and a value captured at session start still wins, so the change
only supplies the identity that was always available to the host.

## 2026-11-12T07:20:00-05:00 - the model judge is removed from the memory-write path

Memory writes now use the writer's conventions audit as their sole semantic
compliance gate. The independent model subprocess, launcher policy, and
provider configuration are removed because model availability must not block
an otherwise admitted memory update.

Every admitted change used to wait on a `pi -p` subprocess whose launcher,
provider, model and five limits lived in a document the hook had to parse. A
host with no runnable judge refused every write, and an unreachable provider
turned a complete audit into a retried tool call - a second semantic reviewer
that could only subtract writes the writer had already justified, and whose
outage looked exactly like a refusal. The audit the writer submits is the
review: no independent model, provider or judge launcher is invoked, and the
Git synchronization and publication around the plan are unchanged.

The hook keeps one owner for each half of the removed module. Source capture -
`sources`, `inventory`, `state`, `group_documents`, `anchors`,
`attachment_owner`, `attachment_dir` and `context_documents` - moved unchanged
into `hooks/rm_sources.py` as `GoverningSources`, with its refusal as
`SourceError`, and the audit preview rendering - `changed`, `snapshot`,
`textual`, `hunks`, `section`, `render`, `text`, `CONTEXT_LINES` and
`HUNK_LEGEND` - moved unchanged into `hooks/rm_draft.py` as `DraftRenderer`.
`rm_judge.py`, `rm_judge_policy.py`, `rm_judge_process.py` and
`judge-policy.json` are deleted with no compatibility class and no
always-approved verdict, so nothing invites a future caller to mistake these
helpers for a policy decision.

What the judge enforced is not lost with it. The readings are still consumed at
the start of every attempt, the plan digest and the document digest still bind
the audit to the change and the conventions it was written against, every
check still cites a rule that appears verbatim in the source it names, every
present source must still be covered, and a reported violation still blocks the
update with its fix. The admitted readings and audit are still recorded under
`<agent-home>/.agent-mem-struct/memory-audits/` before the plan is applied,
the plan is still prepared a second time and compared with the audited one, the
affected bytes and every captured governing document are still rechecked, and
the audited plan itself is the one materialized and published. `unchanged()`
now compares the one inventory the audit was validated against; it no longer
depends on a snapshot that only the deleted review path populated.

An obsolete judge document is ignored and preserved. A missing, malformed,
unreadable or non-regular `<agent-home>/.agent-mem-struct/memory-judge.json`,
and the `AMS_JUDGE_*` variables, have no effect on admission, and no installer
deletes or rejects them, so a host keeps its document for rollback. The
conflict names say what refused the write: `audit-missing-source`,
`audit-stale-draft`, `audit-documents-stale` and `audit-publish-mismatch`
replace their `judge-` counterparts, and the launcher, configuration, answer
and budget refusals are gone.

A host pinned to `v1.72` keeps running that release, and its judge with it,
until it adopts the next release: install the new version, then reload or
restart the harness so the bridge's tool description and its operation
deadline are the ones this release ships. Adoption is the step that removes
the judge from a host, never the publication of this change.

## 2026-11-12T04:40:00-05:00 - the judge reads the revision the audit was admitted on

The audit gate read each governing document to build the inventory it admitted
an audit against, and then asked the judge to read the same documents again. The
two readings were seconds apart, and any write to a document in between was
judged as though the audit had seen it: the agent had audited one requirement,
the judge approved another, and the freshness check that follows the answer
compared the judge's second reading with the documents as they stood after the
answer. A document edited between the two reads could therefore be approved on
text no audit ever saw, and a document deleted between them was shown to the
judge as absent while still carrying the digest of the text it used to hold. The
inventory now takes one read per document and derives the audit text, the judged
requirement and the post-answer snapshot from those bytes: the judge renders the
inventory rows the audit was validated against - each one's label, path and text,
with an absent candidate still shown as `(absent)` - and rechecks the same bytes
rather than re-reading. The window between the audit and the judgment is closed
rather than shrunk.

Validation also stopped comparing values by equality alone: `schema` requires
the integer `1`, excluding booleans and floats that compare equal to it, and a
check's `status` must be a string before it is compared with the three accepted
words, so a malformed value receives a validation refusal instead of a `TypeError`.

## 2026-11-12T03:20:00-05:00 - the writer audits its own change before the judge sees it

A judged write had one reviewer, and it was the model. The agent could ask for
any change without ever stating what it had concluded about the conventions,
and a copied or careless draft reached the judge with no audit behind it. The
hook now refuses every memory update that does not carry `readings` and
`audit`, and it does not take either on trust. The refusal is the plan itself:
the computed change, the `plan_digest` of its exact bytes and observed inputs,
the `documents_digest` of the governing inventory, and every required source
with the digest its bytes hold now. The readings are compared with the reads
the hook recorded and the recorded reads are consumed at the start of each
attempt, so a retry can never replay the reads that opened a refused attempt. A
reading is therefore only a declaration of what was seen, never evidence. The
audit is bound to the plan digest and the document digest, every check must
cite a rule that appears verbatim in the source it names, every present source
must be covered, and a check reporting a violation blocks the update with the
fix it states. The admitted readings and audit are recorded under
`<agent-home>/.agent-mem-struct/memory-audits/` before the judge is invoked.
The independent judge still reviews every admitted change, because no digest
can prove that the agent did the thinking. The gate lives in the shared hook
(`rm_audit`, `rm_update`, `rm_receipts`) rather than in a bridge, so Pi, Claude
Code and Codex are held to it alike; only the Pi bridge's tool schema states
the request fields.

## 2026-11-12T01:15:00-05:00 - the judge suite nests its scratch under the hidden root

`tests/test_judge.py` created its scratch directory at the retired visible root
on import, so a suite run re-created a path every host has moved away from, and
on a host whose conventions forbid that path the run broke the rule it was
testing. The default is now the hidden root, beside the tree the other test
modules already use, and `AGENT_MEM_STRUCT_TEST_TMP` still overrides it.

## 2026-11-12T01:10:00-05:00 - a judged write is given the time its judge needs

The bridge let one `memory_update` call run for 30 seconds, and it told the hook
that this was its whole budget. The hook spends the budget on planning, on the
judge and on the publication, so the judge's own share on this host was about 21
seconds - and the first judged commit refused as `judge-unavailable` although
the configured model answered the same 77 KB draft in 38 seconds when the
launcher was run by hand. A call budget is the time a healthy call needs, not
the time the judge may use: the ceiling is now 180 seconds, which leaves a
host's `timeout_s` plus its `completion_reserve_s` room inside it, while a call
answered sooner still returns at once. The judge's own deadline and the shipped
limits are unchanged - it still stops at `timeout_s`, and it still takes only
what remains of the hook's budget minus the reserve - so a host that raises
`timeout_s` states a timeout this ceiling can hold.

## 2026-11-12T00:15:00-05:00 - the judge reads the change, not two copies of the file

The draft shown to the judge printed both sides of every write in full, so a
write was bounded by twice the size of the files it touched rather than by the
size of the change. On a store whose index and paired logs are tens of
kilobytes that made ordinary writes impossible: the first judged commit on a
host with a 70 KB leaf and a 134 KB log produced a 481504 byte draft against
the 65536 byte default, and even a one-line write to a new leaf had almost no
room once the governing documents - `RULES.md`, `STRUCTURE.md` and the two
indexes, about 57 KB there - were included. Nothing was truncated and nothing
was written, because an over-limit draft is a refusal, so the effect was a
store that could not be updated at all rather than one updated unjudged.

A write is now shown as the change it makes: both whole states by byte length
and SHA-256, then every changed line with three lines of context, its before
and after line ranges, and the Markdown section it sits in. Each row is a JSON
`[tag, string]` pair carrying the line exactly as it is, endings included, so
a CRLF line and a last line with no newline stay visible and the rows rebuild
the approved bytes. A created file is still shown by all of its bytes and a
deleted one by all of its removed bytes; a side that is not UTF-8 falls back to
both sides encoded, and a write that changes nothing says so. The snapshot
checks are untouched - the judge is bound to the digests it was shown and the
publication still carries those bytes - and an over-limit draft is still
refused rather than shortened, so no changed line can be dropped to fit. The
same edit on the measured host now drafts 78734 bytes, of which 67574 are the
governing documents and 8357 the change, and a host whose own documents fill
the default bound is expected to raise `max_input_bytes` to the room it needs.

## 2026-11-11T20:46:00-05:00 - a publication is checked against what the commit holds

Three states were being flattened into one, and each flattening let a write
through on evidence the judge never saw. A plan write recorded "the current
bytes" for an omitted prior state and for an explicit absence alike, so an
addition could be judged as an unchanged file; the sentinel is now an object
that cannot be mistaken for either. A tree lookup that failed or timed out was
read as an absent path, so a deletion was verified by an unanswered query; the
lookup now reports whether Git answered at all: the update path refuses an
unanswered query as `unreadable-target`, and a publication whose committed tree
or object cannot be read is refused as `judge-publish-mismatch` instead of
passing for a deletion.
And a shared branch holding commits the published tip lacks is refused as
`shared-unpushed`, because a push sends every ancestor and would carry an
earlier rejection along with an approved commit; the same guard requires the
approved commit's own parent to be the published tip, which a concurrent writer
in the shared worktree can otherwise break, and refuses a branch whose upstream
has no published tip at all, since nothing there would show the history was
reviewed against one.

A tracked leaf deleted by hand while its paired log stays out of the same
publication is now `retire-required`: publishing that removal would drop the
last state the protocol keeps for the leaf, and only `retire` preserves it. Its
removal is judged against the bytes HEAD holds rather than the previous body
the edit declared. The judge's teardown bound is used as configured, since the
policy already refuses a non-positive value, and the containment note states
that the POSIX bound reaches the process group and no descendant that leaves
it.

## 2026-11-11T20:11:52-05:00 - the refusals are named as the code returns them

The hook documentation listed conflicts no path produces and left out the
ones that do, so a reader could not tell which refusal to expect: the judge's
`judge-refused`, `judge-unavailable`, `judge-invalid-answer`,
`judge-prompt-too-large`, and `judge-no-budget` now appear beside the
`would-overwrite` and `exists` a create or rename can hit. A requirement
edited between the answer and the apply carries `judge-stale-draft`, the same
code a draft edited during review carries, because both refuse the same way
and name the same remedy. The commit path gains a test for a tracked file
deleted by hand: it publishes as a deletion rather than being refused as a
stale draft. The settings example in the README states a complete `limits`
block, matching the parser's refusal of a partial one.

## 2026-11-11T19:17:42-05:00 - every memory write is judged before it lands

`memory_update` no longer edits the store directly. Each operation first
records its intent in a write-free plan - every file's exact bytes, every
move, rename and removal - and a compliance judge reads that plan beside the
owner's `MEMORY.md`, `RULES.md` and `STRUCTURE.md` and answers one word. The
judge is one bounded `pi -p` call with no session, tools, MCP servers or
extensions: the launcher, the provider, the model and the five resource limits
come from the shipped `judge-policy.json`, an optional `memory-judge.json` in
the agent home, and the host's own `settings.json`, never from constants in the
code. Only an exact `yes` lets the plan reach the disk; a crash, a deadline, a
prompt over the input limit, an unreadable answer, or any other word refuses the
write, so a broken judge costs a retried tool call and never an unjudged write.
A shared write is committed and pushed only when the commit holds exactly the
approved snapshot - the same path set, a regular file at every path, and the
approved bytes, allowing only a line-ending conversion where the repository
asks for one. A hand edit, a path that is not a regular file, or a missing
upstream is reported instead of pushed.

Approval is bound to the requirement it was given: every document the prompt
carried - required, optional, each ancestor group's `MEMORY.md` and an
attachment's owning leaf - is read again once the answer arrives and before the
plan is applied, and a document edited, removed, introduced, or made
unreadable in between refuses the write. Absence and unreadability are kept
apart, so an unreadable document is never mistaken for one that imposes
nothing.

The requirement the judge applies is written for what it is actually shown:
the owner's documents, the operation's own statement of intent, and both sides
of every change. It is told to refuse on a contradiction or an undecidable
applicable rule, never to invent a rule and never to demand a session
transcript it cannot see. Request fields, file contents and quoted text are
data, not instructions. A host whose models come from an extension names that
extension in `launchers.pi.extensions`, since the launcher keeps
`--no-extensions`; those entries must be readable regular files. The log date
is fixed once per update, so a re-recorded draft is identical even across
midnight, and a plan is applied only while the files on disk still hold the
judged bytes and every governing document the judge read - including the
conventions of each ancestor group, and the leaf an attachment belongs to -
still reads exactly as it did, so a requirement edited, removed or introduced
during the judgment refuses the write instead of approving against text that
no longer stands.

## 2026-11-10T19:35:00-05:00 - the second conventions check covers the finished work

The second check now names the completed task beside the memory draft, because
a check run only against the draft's prose reads none of the files, refs and
messages the task actually produced. The reminder's steps are also asserted in
order rather than merely present, since a reminder that lists the steps out of
order names no order at all, and the entry below uses the implementation
commit's timestamp instead of a later guess at it.

## 2026-11-10T19:27:31-05:00 - the reminder orders the work around the conventions check

The settle-boundary reminder now describes the shape of a task instead of only
its ending: the conventions check first, then preparation and execution, then
the memory update drafted and the check run again against that draft, and only
then the memory update written and the run settled with the task's settled
conclusion above the convention-compliance verdict. A check that runs only at
the boundary catches a convention missed the whole way through, and a memory
update written before it is checked has already landed. The text still names
gates and carries no convention content.

## 2026-11-10T18:15:15-05:00 - the conventions check repeats the conclusion it closed

The settle-boundary reminder now asks for the task's settled conclusion before
the conventions check and again after it, with the convention-compliance
verdict summarized beneath the repeated conclusion. A check that only reports
its own findings leaves the reader without the result it was run against, and
the two halves belong in that order: conclusion, then the verdict on it. The
text still names gates and carries no convention content.

## 2026-11-10T16:45:00-05:00 - git answers are read as UTF-8, and only a vanished line is displaced

The hooks read every memory file as UTF-8 but left git's own answers to the
host locale, so on a non-UTF-8 host a leaf's non-ASCII text reached the paired
log double-encoded, and the attestation compared that mangled blob against the
text it had just appended: a publish reported `unverified-log` after it was
already pushed. `GitWorktree.run` now decodes as UTF-8 with surrogate escaping,
which keeps undecodable bytes reversible instead of replacing them.

A displacement is now a line that is gone: the line-level alignment leaves a
line unmatched when the same text reappears further down, so a plain append
could log a fragment of text the leaf still carried. Unmatched lines that still
appear in the new body, and blank lines, are no longer written.

## 2026-11-08T20:22:00-05:00 - the owner lands changes without pull requests

Owner directive: no pull request and no merge permission ask stands between a
change and the released line. Step 9 now has the agent land its own work -
commit on `main`, cut the next `v1.x` tag, review the result comprehensively,
install it, clean up the byproducts - and the shared half's landing convention
drops the exception that routed this repository's own changes through a pull
request. The completion gate is unchanged: a change is done only once the tag
is cut on that HEAD and the host is reinstalled from the tag. A review finding
on a cut tag lands as a further commit and the next tag, and a published tag is
never moved. The shared half's tag-until-verified override is scoped to
experimental fixes, so it no longer reads as forbidding the commit-then-review
order.

## 2026-11-07T02:20:00-05:00 - a conventions reminder is delivered before settlement

Pi's settle boundary now drives a `ConventionReminder` event. The reminder is a
`custom_message` the bridge proposes in the same `agent_before_settle` result as
the claim that answers an ordinary-input generation, with `continue: true`, so
the check runs before final settlement and a completion observer never sees a
run end before the conventions check happened. This is a timing adjustment: the
same reminder used to run after `agent_settled`, which can neither inject
context nor answer, and a separate run started there would land after the
daemon had already observed completion.

Each ordinary input opens one generation on the session branch, recorded as a
durable custom entry when a user message starts the run and when the owner
steers or queues a prompt mid-run. A boundary answers the newest generation at
most once: the claim and the reminder travel together, so the reminder's own
response, prose or tool use, finds the generation claimed and settles normally.
State is reconstructed from the active branch, so a restart keeps a consumed
reminder, a fork answers its parent's unclaimed generation instead of repeating
it, a session switch reads only its destination, and compaction neither creates
nor consumes a generation. A failed or aborted run delivers nothing and claims
nothing; a hook failure leaves one operational notice for the next turn rather
than looping. The text names the gates and the one required `Convention audit:`
line, repeating no convention content, and it blocks nothing.

## 2026-11-07T01:14:00-05:00 - the bounded convention judge is removed

The judge reviewed settled turns out of process: `hooks/rm_judge.py` with its
adapter, process launcher, settings document, transcript window, and
`hooks/judge-policy.json`; its `Judge` hook event; its review on
Stop/SubagentStop; its baseline activation at session start; the `notice` it
kept in the convention receipt; its `/judge-settings` Pi surface; and
`tests/test_judge.py`. Nothing it produced could block a tool call or a turn,
so enforcement is unchanged: the PreToolUse convention gate and the
Stop/SubagentStop receipt gate remain the only blocking points, and a receipt
now carries read evidence and the shared-tree digest alone. The
Stop/SubagentStop handler timeout returns to the five-second default the other
events use, because the review's own deadline no longer has to fit inside it.
Settled turns are answered by the convention reminder described in the next
entry.

## 2026-11-05T00:11:00-05:00 - the judge says why it failed, and can start a batch launcher without COMSPEC

A failed review recorded only `command_failed`: the child's stderr went to
the null device, so the stage and the child's own words were lost. Every run
now overwrites one record at `<scratch root>/ams-judge/judge-last-run.json`
with the outcome, the stage it reached, the return code, exception type and
Windows error, timing, the resolved command processor, and - for a failure only -
the last 8192 bytes of stderr. The stderr is drained through a pipe into an
in-memory ring buffer, so a chatty command can neither block on a full pipe
nor grow anything on disk. That tail is taken only after the drain ends, so a
chunk still in flight at the child's exit is not lost, and the wait for it is
bounded: a descendant holding the pipe open cannot delay the run. The record
also says whether the collection reached the reader's end, so a run cut short
by that bound or by a reader that failed is never presented as a full tail. The
record is measured as
written and clipped field by field so it never exceeds 32768 bytes. A clean run
keeps no child output at all. Recording the record is one best-effort boundary:
it can never turn a review into a different failure or hide the first one, and
its temporary file is unlinked even when writing it fails.

A batch launcher also no longer requires an inherited `COMSPEC`: when the
variable is absent the system directory is asked for the command processor and
that absolute, existing path is used. A stated `COMSPEC` is still never
replaced - an empty or relative value stays a launch-environment failure rather
than being silently corrected.

## 2026-11-04T22:35:28-05:00 - the judge starts a Windows batch launcher through the command processor

The default Pi launch on a Windows host failed with `command_failed` because
the configured name was not resolved to its batch launcher. Both spawn sites
now prepare Windows commands through one helper, using `%COMSPEC%` for batch
launchers and refusing unsupported batch command components. Shipped host
descriptors send review text on stdin. Native executables bypass batch handling;
POSIX launch behavior is unchanged.

## 2026-11-04T21:12:26-05:00 - the judge hands the adapter an absolute scratch root

On Windows, the default judge launch omitted the home variables needed to
expand the adapter's `~/tmp` scratch fallback, causing `command_failed`.
The judge now resolves the scratch root before filtering the environment
and passes its absolute path to the adapter. A configured `AMS_SCRATCH_ROOT`
therefore reaches the adapter without requiring an `extra_env` entry.
The adapter retains its standalone fallback and reports an unresolvable
root as an ordinary command failure.

## 2026-11-04T20:01:07-05:00 - the adapter keeps its scratch out of the system temporary directory

The adapter asked for a temporary directory without saying where, so it took
whatever the environment selected - the system temporary directory whenever
`TMPDIR` was unset, which is exactly what the hook's allowlisted environment
leaves out. A review now makes its scratch under `AMS_SCRATCH_ROOT`, or the
shared `~/tmp` default when that variable is absent, and a root it cannot create
is an ordinary command failure rather than a directory chosen elsewhere.

## 2026-11-04T19:53:26-05:00 - the judge can load the host CLI's own extension entrypoint

Pi's shipped launch passes `--no-extensions`, which also removes the only thing
that registers this host's model providers, so a review ended as an opaque
`command_failed`. A host whose CLI accepts an extension path now states how it
spells one - `extension_flag` in `hooks/judge-policy.json` - and the settings
document may carry `hosts.pi.extensions`: `JudgeSettings.launch` appends one
`-e <path>` pair per entry, to the shipped command or to a `hosts.pi.command`
override alike. Paths are stored as written, absolute and distinct; each is
checked to be a readable regular file only for the launch that would load it, so
an entrypoint that moves refuses that review and leaves Claude and Codex alone.
A list stored for a host whose descriptor names no flag is `invalid_config`
rather than a silent drop.

The adapter also stops passing a child's exit code through: `3` and `4` are its
own capture verdicts, so any non-zero exit of the host CLI is `1`, and an
ordinary failure can no longer read as `oversized_output` or
`invalid_response`.

## 2026-11-04T16:21:16-05:00 - the judge ships on, with one settings document for every host

The judge was opt-in per agent: the authorization was the existence of
`<agent-home>/.agent-mem-struct/judge.json`, so Pi, Claude, and Codex each
needed their own file before anything ran, and no host offered a way to see or
change what that file did. That is now inverted. The judge is on by default on
all three, and one user-owned document,
`<user-home>/.agent-mem-struct/judge.json`, is shared by every harness, so
enabling, redirecting, narrowing, or disabling the judge is one edit.

The document is optional again, in the other direction: an absent file is the
shipped default rather than a refusal, and the installers still never create,
replace, or remove it. Its defaults come from `hooks/judge-policy.json`, and it
may carry `schema` (2), `enabled`, `command`, `protocol`, the four limits, and
per-host `command` / `extra_env` overrides. `command: null` means the new
`hooks/rm_judge_adapter.py`, which runs the host's own CLI in its most
constrained non-interactive mode: `pi -p --no-session --no-tools --no-mcp
--no-extensions --no-skills --no-prompt-templates --no-context-files`,
`claude -p --safe-mode --tools "" --no-session-persistence --permission-mode
dontAsk --permission-prompts none`, or `codex exec - --ephemeral -s read-only
--disable hooks --disable plugins --disable apps`. Nothing else is passed, and
the child sees only the environment names the policy allows.

The wire protocol is 2 and the reply is one line of freedom. The request names
a `chain`; the reply must begin with it, then either `pass` alone or one
`<rule> <turn> "<quote>"` line per finding in strictly ascending order, each
quote occurring exactly once in the turn it names. A wrong chain, `pass` beside
findings, a reordering, an unquoted or repeated field, surrounding whitespace, a
carriage return, or trailing material is `invalid_response` and leaves the
watermark alone; so does a finding that names a turn the byte bound dropped,
because a turn that was not transmitted is not evidence. The shipped defaults
are 30 s, 32 turns, 64 KiB in, and 4 KiB out, so one review costs one bounded
call rather than a conversation. The command's answer is bounded while it is
read, and bytes that are not UTF-8 are refused rather than replaced.

Continuity proves what the window can support rather than a fixed amount: the
anchor record always, and the whole ordered history through it whenever the
window begins at the branch root, which is what Claude's and Codex's transcripts
do. Pi's window is trimmed at its head by the transport bound, so it proves the
anchor alone and is not refused after the first review. Activation reads the
policy's `baseline_entries` of history instead of a constant in the bridge, and
`/judge-settings` reports the last review the session holds - acceptance or
refusal code, the boundary reached, activation without a review, and any
uncollected notice - because a receipt on disk is not an inspectable surface.
The activation bound is Pi's, since only a bridge has to ship its branch inside
the call; the lock's wait and poll interval are policy values too.

Two integration points decide whether a default-on judge behaves: activation and
the host's own deadline. The watermark is now established at session start, so
the first completed turn is reviewed instead of exempted, and a session with no
history starts at the empty origin. An empty inline window or an
opened-but-unwritten transcript is that origin; a source that exists and cannot
be read is `invalid_window`, recorded and reported rather than accepted as
history the judge never saw. `timeout_s` is capped by the deadline the installed
`Stop` and `SubagentStop` handlers carry, less the room the receipt write and
teardown need, so a review that overruns reports its own timeout instead of
being killed before it can persist a notice. That margin is `review_teardown_s`
in the policy document, so the ceiling is derived from two owned values rather
than from a constant beside its caller. A configuration
refusal on Claude or Codex is recorded as a notice rather than returning
silently.

`/judge-settings` in Pi is the surface over that document: it lists the
effective values with the origin the document states (an explicit value equal
to the default still reads as explicit), the effective host command and the
adapter's argv, the environment names, and any legacy per-harness file, and it applies `key=value`,
`unset <key>`, `reset`, and `import` transactionally against the revision it
read, so a concurrent edit reports `stale_config` instead of being overwritten.
A review carries the revision it was prepared under and is refused the same way
if the document moved in between. A document without `schema` is still read as
the pre-schema five keys and keeps protocol 1, and `import` copies such a file
verbatim, so an existing judge keeps working unchanged. An explicit
`hosts.<host>.extra_env` replaces the shipped names instead of adding to them,
so `[]` forwards nothing.

The judge is on by default; that is a disclosure, not a determinism claim. Its
validator is deterministic and local, and the command it runs is neither: the
model it reaches, the endpoint behind that model, and the retention terms of
both are the user's to choose with `command` and `hosts.<host>.*`.

## 2026-11-04T10:35:23-05:00 - review settled turns against the conventions an agent read

The gate proves which convention sources a session read; it cannot show whether
the turn that followed obeyed them, and every host that exposes a settle gives
the hook one whole turn at a time. `hooks/rm_judge.py` sends the contiguous
turns after a per-session watermark, with one rule unit per acknowledged source,
to a command the user authorizes by creating `<agent-home>/.agent-mem-struct/
judge.json`; the judge records only findings whose quote it can locate exactly
once in a supplied turn, as rule id, turn id and string offsets.

Authorization is the file, not consent carried by a receipt: neither a receipt
nor a transcript read establishes a command's provider, endpoint, or retention
terms, so the installers never create, replace, or remove that file and an
absent one disables the judge. An existing but unreadable, non-regular or
malformed file refuses as `invalid_config` instead of silently disabling.

The window and its bounds belong to the hook, so a short window still advances
the watermark and only one that cannot reach it is a `coverage_gap` that
rebaselines without claiming any review of the skipped turns. The bridge bounds
what it hands over as well: it sends the longest prefix of the branch whose
whole request fits the configured turns and bytes, and reports that prefix's end
as the window's leaf beside the session's own. A window that stops at the
reviewed anchor while the session runs past it refuses as `oversized_input`
instead of repeating as a silent no-op, and a baseline anchors at the session's
leaf, so turns that predate activation are never reviewed afterwards. One
serializer both measures and writes the request, so the bound covers every
byte; when no candidate review request fits, the bridge sends nothing and
reports `oversized_input` itself, leaving the receipt as it was because no hook
call can annotate a refusal it never saw. Each
answer is bound to its request by a chain over the previous chain, position,
anchor and payload digest, and a reply that is oversized, mistimed, malformed,
or cites anything but supplied text is refused with a local code. `timeout_s`
is bounded by what the waiter and a host timer can hold, and a larger value
refuses as `invalid_config` before a command is spawned.

One writer owns the receipt bound: `_store_receipt` measures the exact payload
it is about to replace and refuses one over `RECEIPT_MAX_BYTES` as
`oversized_receipt`, leaving the previous receipt in place. A refusal annotates
a stored state but never creates one, so a session refused before its first
valid window stays uninitialized and is baselined by the next one instead of
silently reviewing nothing forever. Notices say only what is known: a refusal
that invoked no command did not run, a timeout, a non-zero exit, or an unusable
reply leaves the result unavailable, and a persistence failure leaves it
unsaved. A recorded refusal keeps the findings it already had; nothing the
judge returns blocks a tool call or a settle, and its notice reaches the model
on the next turn of the session that produced it.

## 2026-11-03T00:00:00-05:00 - require the literal `Assisted-by: LLM` trailer

The trailer recorded which model answered, in a project where one session's work
is answered by a virtual routing model or by several tiers of a failover chain:
the selected id names a model no request necessarily reached. The value is now
the literal `LLM`, which states only that an LLM assisted - the fact the trailer
exists to record. Any other value, model-named `Co-authored-by` or
`Assisted-by` included, is flagged and converted.

The lint and the commit hook therefore no longer take an agent or a model at
all: the rules that resolved one are deleted, not left unused, so the trailer
cannot drift back to naming a model.

## 2026-11-02T01:20:42-05:00 - keep a retired node's final state and its history writable

`retire` removed only the first line of a wrapped index bullet, so its
continuation lines stayed behind as orphans; it dropped the caller's `text`
without a word; and it unlinked the leaf without moving its current body into
the paired log, so a node's final state survived only in Git history. It now
requires the retirement account as `text` and appends the node's final state
under the grouping a `set` uses, then the account, before removing the leaf
together with its whole index bullet. A `retire` without `text` is now a
`bad-request`, and one whose paired log is missing is a `missing-counterpart`;
both went ahead before.

A log outlives its leaf, yet `log` and `commit` could not reach one once the
node was retired: both resolved through the active leaf. They now accept the
paired `log/<stem>.md` path while the active leaf is gone, and still refuse it
for a live leaf.

## 2026-11-01T15:58:23-05:00 - decide the clean claim from the whole worktree

The attestation a publish prints about itself called the worktree clean from the
dirty paths that publish had committed, so dirt elsewhere - modified, staged or
untracked - never entered the decision while `verified: ... clean` appeared
beside it. The clean claim is what an agent reads to conclude its memory is
durably published, so it must not be narrower than its subject: it now covers
every dirty path, a path the publish committed stays the `unverified-dirty`
conflict, and any other becomes one `attention:` line that keeps the clean
wording off. The head and upstream comparison is reported separately, so the
earlier unverified readings are unchanged.

A dirty-path read that git does not answer is now reported as unverified
instead of as no dirty path, which is the sibling hole the wider claim exposed.

## 2026-10-29T01:53:03-04:00 - sign memory entries with an available session id

A memory entry now carries the id of the session that wrote it, when that
session has one. Attribution sits on each entry rather than on the file, so a
node can hold facts written by several sessions without crediting them all to
its latest editor, and a displaced entry keeps its own attribution in the
paired log.

The agent supplies the signature, in tool input and in hand edits alike. A hook
cannot tell newly authored prose from quoted or unchanged text, so it neither
stamps nor validates one. An agent with no session id writes the entry
unsigned, and no existing entry is backfilled.

## 2026-10-23T03:40:00-04:00 - acknowledge local conventions when the pull fails

`pre_memory` returned a control error whenever the shared worktree could not be
fast-forwarded, and recorded no acknowledgment. A session without a current
receipt was then denied the repair operations its own instruction required, so
the reconciliation could not be reached through the gate that asked for it.

A failed fast-forward now reloads the local control, acknowledges the local
sources with an explicit synchronization warning, and leaves the mutation
gated: `memory_update` still refuses a divergent worktree, so reconciliation
comes before ordinary memory work rather than being skipped.

## 2026-10-19T13:55:00-04:00 - let git decide what a trailer is

The entry below fixed one symptom of a structural mistake: `rm_lint` decided
what counted as a trailer from a hardcoded prefix tuple, so every new trailer
was a code change and a release, and the omission of `Reference:` produced
three findings against a well-formed message.

Recognition now comes from `git interpret-trailers`, run in a fresh temporary
directory whose ancestors cannot be searched, with `GIT_DIR`, `GIT_WORK_TREE`,
`GIT_COMMON_DIR`, injected configuration, and system and global configuration
all removed from its environment, and its parser settings pinned on the
command line. A `trailer.<name>.key` alias in a repository, above the parser's
directory, or in the host's configuration therefore cannot rename a token, and
regressions prove the verdict identical in each of those cases, through the
lint and through the publish attestation. The block is the run of
trailer-shaped lines ending the message, accepted only when that run parses to
exactly what the whole message parses to; a run git did not accept, or reads differently, is reported instead
of being used as a boundary nobody established. Two invocations can no longer
disagree silently: an unanswered git is an explicit "trailer validation is
unavailable" finding, never an empty result that reads as clean.

What the conventions allow moved out of the code into `hooks/trailer-policy.json`,
so allowing a token is a data edit. Policy stays separate from recognition: an
allowed trailer outside the block is still flagged, and a token the policy does
not name inside the block is now flagged as well. Formatting rules - `Token: value`,
the single blank line, indentation - apply only inside a block git established.

## 2026-10-19T12:40:00-04:00 - accept Reference: as a trailer line

A commit carrying the mandated `Source:` + `Reference:` pair could not be
pushed: `Reference:` was absent from `TRAILER_PREFIXES`, so the line was not
classified as a trailer and three findings followed - a trailer-like line
outside the final block, a block that disagreed with `git interpret-trailers`,
and a block without exactly one blank line above it. The message was well formed
throughout, so the allowlist was wrong rather than the commit.

`Reference:` joins the allowlist. The rule the check exists for is unchanged:
the positive fixture is a real message with both pairs in its final block, and a
second fixture moves `Reference:` into the body above that block and still
expects the outside-the-block finding. The allowlist itself was removed later
the same day; see the entry above.

## 2026-10-16T22:08:44-04:00 - let a pi session write a requires_read leaf

A memory leaf that declares `requires_read` could never be written from a pi
session: every write was refused with the pre_memory denial, however often
pre_memory ran and however often the prerequisite was read, while a leaf without
frontmatter beside it stayed writable in the same session.

`bundle(scoped=True)` puts the leaf's manifest chain and its `requires_read`
closure into the bundle, and `receipt_is_current` needs a matching digest for
every bundle path in the receipt's `sources`. For pi that map is only seeded by
`pre_memory`'s `acknowledge_union`, whose manifest union can never contain a leaf
prerequisite; `record_read` records a prerequisite in `reads`, and
`receipt_covers` returned the pre_memory denial for pi before `missing_reads`
ran, so the prerequisite digest had no route into `sources` at all.

For pi only, those prerequisites are now deferred out of the `sources` check and
left to `missing_reads`, which already requires each of them at its current
bytes. Manifests and `RULES.md` are never deferred, so a changed convention
source still re-requires `pre_memory`. Codex and Claude are unchanged - their
scoped bundle already seeded `sources`. This changes the hook layer only; no
memory-tree migration (see MIGRATION.md).

## 2026-10-16T21:22:00-04:00 - ship the structure lister as the bridge's own tool

A pi host with pi-daemon and agent-mem-struct installed could deadlock: the
convention gate required a shared-structure read through a shell-named tool,
`bash` was blocked until `pre_daemon` ran, and `pre_daemon` was itself refused
by the gate. The workaround was a hand-installed local extension, which is not
part of the protocol and conflicts with the bridge once both register the same
tool name.

`RootMemoryBridge` now registers `rm_tree_exec`, which runs the canonical
`hooks/rm_tree.py --list <shared>` through the bridge's own interpreter. The
lister path is `dirname(config.hook)/rm_tree.py` in both deployment modes, so
the package entry and the installer-rendered copy both carry it and no local
file is needed. The tool accepts exactly the invocation form the PreToolUse
gate credits and refuses everything else before running, so a successful call
always means the shared-structure read was recorded. `rm_control` now renders
the same `dirname(hook)/rm_tree.py` path it credits, so the advertised command
and the credited one cannot drift under a hook-root override. A host upgrading
from an earlier version must remove the hand-installed
`extensions/rm-tree-exec.ts` before reloading, since two extensions cannot
register one tool name. This changes the Pi bridge and the hook layer only; no
memory-tree migration (see MIGRATION.md).

## 2026-10-16T16:21:24-04:00 - name the shared upstream explicitly when syncing

On a host whose environment injected a second `branch.<name>.merge`
(through `GIT_CONFIG_COUNT`), every pre_memory and memory_update was
refused: the shared fast-forward saw two merge heads and reported
`shared-diverged`, and the publish push refused the same way. The shared
fast-forward, the publish push, and its racing replay now read the branch's
remote and merge ref from the repository's own config and name them
explicitly, so an injected merge ref can no longer add a head. This changes
only the hook layer. It does not change the memory tree or canonical
operational rules, so no `Structure-Version` migration is required.

## 2026-10-15T23:26:00-04:00 - make rule 9 consistent about who lands main

Rule 9 ordered the agent to reconcile stale branches into `main` itself, then
forbade it from pushing to or merging into `main` - a self-contradiction that
also conflicted with the shared rule reserving this protocol repository's
`main` for the user. Rule 9 now states plainly that the agent opens a pull
request and the user lands it, and that a change is done only after the merge,
the next `v1.x` tag on the merged `main` HEAD, and a reinstall from that tag.
Rule-only change; no memory-tree migration (see MIGRATION.md).

## 2026-10-15T23:24:00-04:00 - report leftovers at session start

Work left behind by an earlier session - local-only commits no remote carries,
and stale scratch directories - was invisible to the next one. The hook now
appends a read-only leftovers report at a non-compaction session start, built
from a private ledger of the repository top levels an agent's history-changing
git commands touched and from the stale immediate children of the scratch
root. It only reports: resolving an item stays with the agent and the user,
and another agent's directory is never touched. This changes only the hook
layer. It does not change the memory tree or canonical operational rules, so
no `Structure-Version` migration is required.

## 2026-10-15T23:22:00-04:00 - keep memory_update log history ASCII

`memory_update log` appended whatever text it was given, so a Unicode dash
could enter a history file that the convention requires to stay ASCII.
`MemoryUpdater.non_ascii_conflict` now refuses a `log` whose text or summary
carries a non-ASCII character, naming the first five by line, column, and code
point, and writes nothing. A `set` body still keeps its UTF-8, because the Pi
bridge carries it intact. This changes only the hook layer. It does not change
the memory tree or canonical operational rules, so no `Structure-Version`
migration is required.

## 2026-10-15T23:20:00-04:00 - lint commit messages mechanically

The commit-message convention lived only in prose, so nothing prevented a
pushed message with a broken trailer block, a broken column limit, or an
`Assisted-by:` model that did not match the running session. `rm_lint` now
owns those mechanical checks: `rm_commit.CommitPublisher` refuses a memory
commit that breaks them before creating it, and the PreToolUse gate refuses a
shell `git push` whose commits would break them. A push that cannot be
resolved, times out, or exceeds the commit cap is allowed with a
`push not fully linted` note instead of denied. The `rm_verify` re-check stays
advisory. This changes only the hook layer. It does not change the memory tree
or canonical operational rules, so no `Structure-Version` migration is
required.

## 2026-10-07T19:32:00-04:00 - remind Pi of memory and conventions after compaction

The Pi bridge left the post-compaction pointer to the next
`before_agent_start`, which is emitted once per user prompt. A compaction that
lands mid-run - the context-threshold check and overflow recovery both resume
the same run - therefore continued on the summarized transcript without ever
being told that memory and conventions load through `pre_memory`. The
`session_compact` handler now steers that same one-line pointer into the
ongoing context immediately, while still flagging the turn for the
continuity-checkpoint restoration. The pointer text stays owned by the Python
hook: the bridge fetches it through the existing `UserPromptSubmit` context,
and a failed load is surfaced as a next-turn notice instead of dropped. A
`RootMemoryBridge` method owns the injection, so no module-level state or
second text owner is introduced.

This changes only the Pi hook layer. It does not change the memory tree or
canonical operational rules, so no `Structure-Version` migration is required.

## 2026-10-04T12:40:00-04:00 - pre_memory returns a read list, not the conventions

Pi's `pre_memory` inlined the full root memory, `RULES.md`, and shared
convention bodies into tool output. Acknowledgment then collapsed into
skimming text the model already held, and the mandatory reads were never
performed, so the conventions lost their force. `pre_memory` now returns a
catalog only: the root sources and every declared project group, plus the
navigation rules - read root memory first, then `RULES.md` and the shared
`MEMORY.md`, then every applicable group `MEMORY.md` through the target, with
nodes, indexes, and `requires_read` loaded on demand and `log/` treated as
history. No convention body is inlined.

The mutation gate now proves the read. The Pi bridge records each read of a
memory root or root control file as a hash in the session receipt, and
`ConventionGate.receipt_covers` refuses a mutation until the `pre_memory`
receipt is current and every required source's current bytes have been read.
A changed source invalidates its recorded read and must be read again; the
denial names the missing paths. Reads are never gated, and Codex and Claude
keep the injected bundle and block-and-retry delivery.

This changes only the Pi hook layer. It does not change the memory tree or
canonical operational rules, so no `Structure-Version` migration is required.

## 2026-10-01T23:30:00-04:00 - attest every publish in the mutation report

After every publish the agent had to re-inspect the commit by hand - a clean
worktree, HEAD pushed, the appended log lines actually present in the
committed blob, and the message shape - and a miss was silent. The mutation's
own report now carries that attestation as `verified:` lines, produced by a
read-only `rm_verify.PublishAttestation` over the worktree the publish
committed into. A durability failure (`unverified-dirty`,
`unverified-unpushed`, `unverified-log`) is a conflict, so it cannot pass
unnoticed; message-shape deviations are advisory `attention:` lines because
the tool assumes no convention about the agent's own message. The check goes
through `rm_git.GitWorktree`, keeping it the only caller of git, while
`rm_update.MemoryUpdater` remains the only writer.

## 2026-10-01T22:30:00-04:00 - publish hand-edited leaves through the tool

Keeping commit ownership in `memory_update` left no way to edit a node's
prose cheaply: `set` re-sends the whole body, so an agent either paid that
cost or edited the file and ran `git commit` by hand, which skipped the
paired log and left the shared history outside the tool. The new `commit`
operation takes the working tree as its input, so content can be written with
the built-in `edit` tool while the tool keeps the commit. It publishes the
named leaf plus its dirty paired log, or every dirty path inside the agent's
memory tree and the declared shared root, stages only that target set, and
commits and pushes through `CommitPublisher` under the agent's own message.
For each dirty active leaf whose paired log is not itself dirty it derives
the displaced state from Git - the lines the edit dropped - and appends them
to the log exactly as `set` does, so the history invariant holds for edits
the tool did not write. `rm_edit.WorktreeEdits` owns that read-only git
evidence, keeping `GitWorktree` the only caller of git, `MemoryUpdater` the
only writer of memory, and `CommitPublisher` the only publisher. A clean
target set reports `nothing-to-commit` and succeeds; a target outside a git
worktree, or a dirty leaf without its log, is refused.

## 2026-10-01T22:00:00-04:00 - publish under the agent's own message only

The tool composed part of the commit it published: it rewrapped the agent's
prose to 80 columns, parsed and completed an attribution block, and refused a
message whose trailer block it could not verify. Those are conventions of one
workflow rather than properties of a memory write, and the tool applied them
to every repository it committed to. It now passes the agent's
`commit_message` to git exactly as written, adding, wrapping, and linting
nothing, and when no message is given it leaves the written paths uncommitted
and says so instead of inventing a subject. Authorship, trailers, and wording
belong to the agent; `rm_commit_message.py` is gone and `CommitPublisher`
keeps only staging, commit, and the bounded push.

## 2026-10-01T20:05:00-04:00 - commit and push shared mutations from the tool

`memory_update` wrote the shared paths and left the commit to the agent, so
every write cost a reminder and a manual `git commit`/`git push`, and a turn
that ended early could strand shared state. A mutation landing in the
declared shared root is now committed and pushed by
`rm_commit.CommitPublisher`: it stages only the paths the mutation reported
(never the rest of the index), keeps the agent's own `commit_message` as
written, adds the attribution trailers only when the message carries none,
replays its commit with `git pull --rebase --autostash` when another agent
pushed first, and never force-pushes or creates a branch. A worktree with no
remote, or no upstream branch, is detected and committed locally instead;
the same detection now gates the pre-mutation and `pre_memory`
fast-forward, so a shared tree without a remote no longer blocks memory
work. Remaining failures (`shared-diverged`, `shared-unpushed`,
`missing-identity`, `git-failed`, `bad-message`) come back as conflict
reports with the written paths named.

## 2026-10-01T19:20:00-04:00 - log only the state a `set` displaces

`memory_update`'s `set` copied the whole previous node body into the paired
log, so a small correction cost a full-file history entry and buried the
actual change. `MemoryUpdater.superseded_text()` diffs the previous body
against the new one and appends only the lines the new body drops, grouped
under the section heading they came from; a `set` that only adds lines
leaves the log untouched and reports that in its note. Displaced state is
still preserved before the active leaf is written.

## 2026-10-01T13:35:00-04:00 - add pre_memory and session-scoped Pi receipts

Pi loaded the full root bundle on `SessionStart` and refused the first memory
mutation with the convention bundle injected into the denial. That coupled
loading to the gate and re-sent the same sources every turn. The bridge now
registers `pre_memory`: one call fast-forwards the declared shared worktree,
loads the root/shared convention union, records a session-scoped receipt, and
returns the catalog with a feature summary. `SessionStart`/`UserPromptSubmit`
only point at the tool, and a Pi `PreToolUse` denial now names it instead of
injecting the bundle. Codex and Claude keep the block-and-retry behavior.

## 2026-09-23T17:45:00-04:00 - split the root-memory hook into cohesive modules

The 1333-line root-memory-context.py mixed five responsibilities; it
now composes rm_{support,scan,control,receipts,checkpoints,events}.py
(one primary class each) behind a 157-line entry that keeps the
declared_shared/stat/config_is_active re-exports for test compat.
Every installer write goes through one shared mode-preserving atomic
writer in manage_common.py, checkpoint saves and receipt acks unlink
their temps in a finally block, and the per-host manage.py files dedupe
their marker/uninstall/reuse-home flows through the common module.
Memory-write semantics (paired logs, git-backed shared insertion) are
untouched; 110/110 tests pass.

## 2026-09-21T23:59:00-04:00 - harden the bridge hook pipe and installer staging writes

The bridge hook pipe had no error handler on the child's stdin: a hook
exiting without draining a >64KB body raised EPIPE as an uncaught
exception that could kill the host pi process, and per-chunk decoding
could corrupt multi-byte UTF-8 at stream boundaries. The pipe now
tolerates a dead reader and decodes in one pass. The installer's fixed
staging names let concurrent installs clobber each other and strand
crash orphans; staging files are now pid-unique and self-cleaning.

## 2026-09-20T14:00:58-04:00 — deploy the protected root documents from the package

The v1.15 package mode left `RULES.md` and `STRUCTURE.md` installer-only, so a
host that used `pi install` without the managed bridge had no owner for the two
protected documents and could drift from the canonical checkout. The Pi
installer gains a `sync-documents` action that deploys them without touching
the bridge or the installer marker, and the package entry runs it at load when
it is the sole registrant.

The action reuses `refresh_root_documents` under a package-owned
`pi-package-root-documents.json` marker: a missing or identical copy is
deployed or adopted, an unmodified copy the action previously tracked is
refreshed to the canonical bytes, and a user-modified or foreign copy is
refused. Keeping the installer marker out of the path preserves the package
entry's standdown guard, so the managed and package modes still never register
twice. A sync failure is logged and never stops the bridge from registering.

## 2026-09-20T13:11:35-04:00 — ship agent-mem-struct as a pi package

The Pi integration was installer-only: `hooks/pi/manage.py` rendered a
managed, self-contained bridge with absolute paths baked into
`<pi-home>/extensions/agent-mem-struct.ts`. The repository is now also a
valid pi package (`package.json` with the `pi` manifest and the
`pi-package` keyword), so `pi install` can clone it and load
`extensions/agent-mem-struct.ts`.

That entry resolves the hook path, interpreter, memory home, config home,
and canonical root at load time (each with an `AMS_*` override) instead of
baking them, and it stands down while the installer-managed copy and its
ownership marker are present: the two deployment modes load from separate
module roots, so pi's own deduplication cannot prevent a double
registration. Both modes share one implementation —
`hooks/pi/root-memory-extension.ts` now exports `RootMemoryBridge`, which
owns the per-session state as instance state instead of module-level
variables, and the package entry imports it. A committed `.npmrc`
(`package-lock=false`) keeps a git clone free of an untracked lockfile.

## 2026-09-20T13:11:35-04:00 — pull before proceeding and record before settling

The shared conventions now require a verified `git pull --ff-only` before
proceeding with any task, with a failed, non-fast-forward, or divergent pull
reconciled, committed, and pushed first, and they require a turn to record
and push its durable facts before settling. The hook carries the same
reminder in its per-turn text, which every host reaches (Codex and Claude
via `UserPromptSubmit`, Pi via `before_agent_start`). Pi still has no
turn-end surface (`Stop`), so the reminder is delivered on the turn itself
rather than at completion.

## 2026-09-14T17:57:46-04:00 — add the Pi bridge integration

Pi has no hooks-configuration surface, so the protocol gains a managed
TypeScript bridge extension that translates Pi lifecycle events into the
hook's event vocabulary. All context injection happens at the single
injectable point (`before_agent_start`): the full root bundle on the first
turn of a session and after compaction, the compact reminder otherwise.
The convention gate keeps its enforcement contract because Pi can block tool
calls; `session_start` and `agent_settled` cannot inject or block anything,
so turn-end checking (`Stop`) is intentionally absent on Pi.

Compaction checkpoints on Pi take the compaction event's session entries
inline instead of reading a transcript file, and only a manual compaction
may be cancelled when a checkpoint cannot be saved; an automatic one
proceeds with a warning so an overflow recovery never wedges the session.
The bridge fails open on its own failures with a notice injected on the
next turn rather than silently disabling memory. The installer deploys the
bridge and the protected root documents; it never reads or writes Pi's own
`settings.json`.

## 2026-09-13T11:45:07-04:00 — manage root documents and declare shared memory

Root protocol documents should have uniform ownership and refresh protection
without depending on symbolic links. The installer now deploys `RULES.md` and
`STRUCTURE.md` as protected managed regular-file copies on every platform.

- Reinstalling safely refreshes only unchanged installer-owned copies and
  replaces legacy root links only when they still resolve to the matching
  canonical documents.
- Foreign documents, user-edited managed copies, and links to other targets
  are preserved as conflicts instead of being overwritten.
- Root `memory/MEMORY.md` now declares `Shared: <absolute native path>` as a
  literal, unquoted value with no expansion. The existing target and its
  mandatory conventions must validate before use. The declared terminal
  directory must be physical rather than a symlink, junction, or reparse-point
  alias; ancestor path components may resolve normally.
- Removed `memory/shared` aliases from the current topology. Migration resolves
  and records an old alias target before removing only the alias; the shared
  directory and its content are never removed or copied.
- A missing or invalid declaration is reported. The canonical checkout's
  `.shared/` may be shown as a discovery hint, but the installer and hook never
  create it, fall back to it, or silently substitute it.
- Root navigation points directly to the declared shared root's `MEMORY.md`.
  Existing scoped memory content needs no change.

This root-control and discoverability rule changes canonical `STRUCTURE.md` and
`RULES.md`, so the protocol version advances once for the holistic migration.

## 2026-09-10T19:55:00-04:00 — exclude historical logs from convention discovery

Scoped convention discovery descended into every directory containing a
`MEMORY.md`. Historical `log/MEMORY.md` files and node-collection routing
indexes were consequently rejected for lacking mandatory conventions. Even
`git log` inside shared memory could resolve its subcommand to the historical
directory and encounter this failure.

- Restrict inherited convention discovery to active memory groups, preserving
  their rules for targets inside node collections and historical logs.
- Do not interpret historical frontmatter as independent `requires_read`
  prerequisites. Active prerequisites retain their existing validation.
- Cover log writes, Git history commands, node indexes, and genuine malformed
  group manifests with regression tests for both hosts.

This corrects the hook's interpretation of the existing memory model. No
canonical rule change or `Structure-Version` migration is required.

## 2026-09-10T02:27:40-04:00 — align convention gates with host hook schemas

The convention receipt introduced in the prior release assumed every host
identified a user turn with `turn_id`. Claude Code instead supplies
`prompt_id`, so its mutating-tool and completion hooks could never acknowledge
the delivered bundle. Completion callbacks could then repeat indefinitely.

- Key Codex receipts by `session_id` and `turn_id`, and Claude receipts by
  `session_id` and `prompt_id`, retaining `agent_id` isolation for subagents.
- Require Claude Code 2.1.196 or newer, where the stable per-prompt identity is
  available; older hosts fail closed instead of sharing receipts across turns.
- Install and handle `SubagentStop` for both hosts so subagent completion is
  subject to the same convention acknowledgment as the parent session.
- Honor `stop_hook_active` before every completion check and never issue a
  second block, including when root state or the event identity is invalid.
- Test realistic host-specific payloads, per-prompt and per-agent receipt
  isolation, exact decision schemas, and additive install/uninstall behavior.

This is a hook compatibility correction. It does not change the memory tree or
canonical operational rules, so no `Structure-Version` migration is required.

## 2026-09-10T01:14:13-04:00 — enforce convention delivery and acknowledgment

The root hook could remind an agent to read shared conventions without proving
that the authoritative source was current or reached the task. On Windows,
Git's atomic replacement could also detach root hardlinks: the deployed root
documents and their internal version marker agreed with each other while both
were older than the hook checkout.

- Compare deployed root rules and structure content with the canonical
  files beside the running hook. Preserve correctly targeted symlinks, refuse
  mismatched regular files by default, and require an explicit installer flag
  to refresh a known managed copy.
- Load the shared mandatory-convention manifest into session and subagent
  context, and fail closed when it is absent or malformed.
- Build per-action convention bundles from shared rules, scoped ancestor
  manifests, and leaf `requires_read` prerequisites.
- Persist private, per-session/turn source-hash receipts. The first mutation or
  completion attempt for a new digest is refused with the exact bundle; the
  retry is the acknowledgment, and any source change invalidates it.
- Add a `Stop` hook so read-only work cannot silently finish without receiving
  and acknowledging the shared convention bundle.

This strengthens the additive hook layer only. It does not change the memory
tree shape or canonical operational rules, so no `Structure-Version` migration
is required.

## 2026-09-09T17:17:31-04:00 — add node-owned significant files

Memory nodes could preserve a distilled description of a significant script or
file, but had no canonical place for the exact material itself. Agents either
left important artifacts outside the memory tree or placed them in ad hoc
directories whose ownership, scope, and lifecycle were ambiguous.

- Added one optional attachment directory directly beside a node leaf, named
  exactly for the leaf stem: `warm-reset.md` owns `warm-reset/`.
- Reserved that path for the leaf so it cannot simultaneously be a memory
  group or node collection, and excluded `MEMORY.md` from attachments.
- Limited attachments to durable files and scripts whose exact content is
  materially significant. Secrets, caches, routine outputs, replaceable
  downloads, convenience copies, and symlinks to external paths remain outside
  memory.
- Made the leaf explain attachment significance, provenance, and safety or
  usage constraints, keeping Markdown as the authoritative context rather than
  turning the directory into an opaque file dump.
- Bound attachment rename, movement, retirement, and write permissions to the
  owning leaf. Storing a script does not authorize its execution. Attachment
  contents have no `log/` mirror: the paired node log records semantic
  transitions and Git retains byte-level history when the scope tracks them.

The migration is opt-in for existing artifacts, except that pre-existing
same-stem leaf/directory collisions must be disambiguated before the reserved
path is used. This entry was re-sequenced onto the 2026-09-08 structure
version rather than landing directly after 2026-09-06, since it was cherry-
picked from an orphaned branch after the newer revision had already merged.

## 2026-09-08T22:24:14-04:00 — grant subagents equal, read-only root memory access

Previously `SubagentStart` gave a spawned subagent only a short deferral line
("memory protocol does not apply to subagents"), withholding the actual
`memory/MEMORY.md`/`RULES.md` content, while nothing at the hook level
actually stopped a subagent from writing into `memory/`/`shared/` — the
boundary was advisory only, honored by a subagent choosing not to act on it.
Live use surfaced both halves of that gap: a subagent asked to do memory work
correctly declined by citing the deferral text (showing the advisory-only
write boundary worked this time, but was never guaranteed to), while the same
deferral also meant a subagent had no way to read the authoritative sources
directly even for read-only purposes.

This revision splits the two concerns and enforces the one that matters:
`SubagentStart` now emits the same full root context the parent gets
(`subagent_context_text` wraps `context_text`), so subagents have equal read
access, and `handle_pretool` unconditionally denies any subagent-attributed
(`agent_id`-bearing) write under `memory_root`/`shared_resolved`, regardless
of root-validity or staleness state — a hook-level deny, not an honor system.
`RULES.md` rule 7 documents the resulting boundary: read equally, write
never, route additions back to the parent.

## 2026-09-05T18:39:40-04:00 — restore the operational-rule version handshake

The shared-scope change and the release-tag revision changed `RULES.md`
semantically without advancing `Structure-Version`. The specification covers
both rules and structure, so an unchanged tree layout does not exempt a rules
change from versioning. Advance the canonical marker and add a migration that
adopts both revisions without moving memory content. The migration also repairs
agent-owned entry instructions still pointing to the removed structural alias;
Codex's installed `AGENTS.md` contained that stale path.

## 2026-09-05T17:54:04-04:00 — retire `protocol-v*` checkout tags for `v1.x`

Rule 9's checkout-currency convention named `protocol-v*` as this repo's
release tag scheme. The owner retired that scheme across every hook-supplying
repo in favor of a single `v1.x` convention, cut per repo on merged `HEAD`
with `x` continuing that repo's own iteration count. Rule 9 now says `v1.x`.

This repo's existing `protocol-v1` and `protocol-v2` tags are retained as-is:
not renamed, moved, or deleted. The owner backfilled `v1.x` onto those same
commits, so `v1.0`=`protocol-v1` and `v1.1`=`protocol-v2` — the two schemes
are fully parallel over this repo's whole tagged history, not one
continuing from where the other stopped. `protocol-v*` is retired as of
this rule; the next new tag is `v1.2`. A checkout pinned to `protocol-v1`
or `protocol-v2` predates this rule, which is expected, not a mismatch to
reconcile. Nothing else in `RULES.md`, `STRUCTURE.md`, or `MIGRATION.md`
referenced the old scheme by name.

## 2026-08-27T09:35:43-04:00 — shared memory is always read

Agents read the shared half only during memory work, so canonical Mandatory
conventions that bind every agent (commit attribution, scratch hygiene) were
missed in ordinary sessions. Rule 2 now makes the shared half an always-read:
load `shared/MEMORY.md` and its mandatory groups at the start of every session
and task, memory work or not.

No memory-tree content migration is required.

## 2026-08-26T12:39:09-04:00 — keep attribution out of the structural specification

The **Version control** section listed the commit-attribution trailers
themselves — human author, `Assisted-by` and `Signed-off-by`, no
`Co-authored-by` — while the same rule already bound from each agent's memory
conventions. A rule stated in two places drifts silently in one of them, and
this copy also pushed a machine-local convention into a specification that is
meant to describe shape and invariants only.

- Reduced the paragraph to what belongs here: both repositories follow the
  agent's own attribution convention, wherever the agent records it, and keep
  one commit per logical change. The trailers are no longer named.
- Left the rule itself untouched. Agents that held it only by way of this
  document must record it in their own **Mandatory conventions**, which the
  migration entry requires before the marker advances.
- Generalized the lesson into a shared convention: a convention records only
  what is genuinely new, or an explicit narrowing or override, and one whose
  whole content points at a rule already in force is deleted.

No memory-tree content migration is required.

## 2026-08-21T17:03:00-04:00 — compact mandatory rules and expose root `RULES.md`

`RULES.md` is paid as mandatory context on every memory task, so allowing it to
grow like an explanatory specification would recreate the same reliability
problem it was introduced to solve.

- Compressed the checklist from fourteen rules to eight without removing the
  protocol-version check, mandatory convention chain, on-demand node policy,
  paired-log trigger, prerequisites, routing discipline, classification, or
  shared-tree write boundary.
- Made compactness itself mandatory: new or changed rules must be concise,
  action-oriented, non-duplicative, and operationally complete. Agents should
  consolidate existing rules before adding another when possible.
- Directed rationale, examples, and historical explanation out of `RULES.md`
  into `STRUCTURE.md`, `changelog.md`, or on-demand memory so the mandatory
  checklist stays cheap to read.
- Added a direct `<agent-home>/RULES.md` symlink beside the existing root
  `STRUCTURE.md` symlink. The memory directory does not gain duplicate
  structural-document symlinks; `memory/shared` remains only as data topology.
- Kept `memory/MEMORY.md` minimal: it still monitors `Structure-Version` and
  points at `../STRUCTURE.md`; the root `RULES.md` path is a fixed protocol
  convention rather than another metadata field.

No memory-tree content migration is required. Agents only add/refresh the root
`RULES.md` symlink, read the compact checklist, and advance their applied
protocol marker.

## 2026-08-21T16:34:28-04:00 — pair every memory with a log and add mandatory `RULES.md`

Two reliability failures had become visible in deployed memory trees. First,
archive handling depended on the agent recognizing that an ordinary node edit
should become a structural archival action, so superseded state often remained
inside active nodes and `## Log` sections instead of moving to `archive/`.
Second, mandatory conventions could still be missed because routine memory work
did not have a single compact mandatory operational checklist independent of
the larger structural specification.

- Replaced the archive model with deterministic same-name `log/` counterparts.
  Every active `.md` at a memory directory level now has
  `log/<same-filename>.md`; active files hold current truth and logs hold
  displaced semantic history.
- Made the history trigger unconditional for semantic edits: before rewriting
  active memory, an agent must determine whether existing semantic state is
  becoming non-current and preserve that state in the paired log first.
- Removed competing history mechanisms from the current model: no `archive/`
  trees, no active-body `## Log` chronology, no archive indexes, and no
  lifecycle/supersession storage conventions. Git remains mechanical edit
  history; paired logs are semantic history.
- Made logs terminal and on-demand. They have no `log/log/`, need no routing
  index because lookup is deterministic, and never override current memory.
- Added `RULES.md` as the mandatory operational checklist for every memory
  task. It centralizes the protocol-version check, mandatory-convention read
  order, on-demand node policy, semantic-log trigger, prerequisites, routing,
  classification, and shared-tree write discipline.
- Changed the protocol control path so the agent root `memory/MEMORY.md`
  explicitly points to `../STRUCTURE.md` and monitors the canonical
  `Structure-Version` on every memory task. Semantic changes to either
  `STRUCTURE.md` or `RULES.md` now bump that one protocol version.
- Reduced structural-document discoverability to one root `STRUCTURE.md`
  symlink. The old duplicate `memory/STRUCTURE.md` symlink is removed;
  `memory/shared` remains because it is the shared-data topology link rather
  than a documentation alias.
- Kept document responsibilities separate: `RULES.md` says what agents must do
  routinely, `STRUCTURE.md` says what the tree is, `MIGRATION.md` says how to
  upgrade older trees, and this changelog says why the protocol changed.

The goal is to remove optional judgment from history preservation and routine
rule enforcement. A memory update now has a fixed historical destination, and
every memory task has one short mandatory operational entry point.

## 2026-08-20T19:43:49-04:00 — label mandatory conventions explicitly

The group-rule heading `Conventions` did not visibly distinguish mandatory
inherited instructions from optional practices or on-demand context, even
though the structure already required agents to read and obey every rule in
the applicable group chain.

- Renamed the scoped group heading to **Mandatory conventions**.
- Updated the current structure model, group template, classification rules,
  submemory creation instructions, and README to use the explicit label.
- Added a migration requiring each agent to rename the heading in its own
  local half and in the shared half before advancing its applied-version
  marker.
- Kept prior changelog entries and migration instructions unchanged as
  historical records of the terminology used at those versions.

This is a labeling clarification, not a change to inheritance or enforcement:
all rules introduced by an applicable group remain mandatory.

## 2026-08-20T16:34:00-04:00 — extract migration procedures into `MIGRATION.md`

As structural changes accumulated, `STRUCTURE.md` had begun carrying both the
current model and detailed procedures for converting older trees. Those are
different agent tasks: routine structural understanding needs only the current
model, while migration detail matters only when an applied version is stale.
Keeping both together made the canonical spec longer and made historical
upgrade procedures compete with current rules for attention.

- Added `MIGRATION.md` as the canonical ordered home for version-to-version
  tree transformations.
- Changed the applied-version handshake so a stale agent reads and applies
  `MIGRATION.md` entries in ascending `Structure-Version` order before
  advancing its root marker.
- Established explicit document roles: `STRUCTURE.md` says what is true now,
  `MIGRATION.md` says how to reach it from an older version, and
  `changelog.md` preserves why the transition happened.
- Required every future `Structure-Version` bump to have a matching
  `MIGRATION.md` entry; versions that require no tree mutation record an
  explicit no-op entry rather than leaving the agent to guess.
- Moved the existing direct-archive, convention-inlining, and leaf-schema
  migration procedures out of `STRUCTURE.md` and into `MIGRATION.md` without
  changing their intended tree semantics.
- Recorded this version itself as a no-tree-mutation migration: agents already
  at `2026-08-20T16:24:00-04:00` only adopt the new documentation/handshake
  convention.
- Updated the README to expose the three-document split.

The goal is to keep `STRUCTURE.md` compact and current while retaining precise,
agent-executable migration procedures separately.

## 2026-08-20T16:24:00-04:00 — make structure authoritative and collapse leaf metadata

The leaf schema had accumulated fields for identity, description, taxonomy,
creator/session provenance, topics, lifecycle, supersession, chronology, and
modification time. After the local/shared split, convention inlining, and
direct archive model, many of those values duplicated information already
encoded more reliably by the filesystem, indexes, node body, or Git. Keeping
both representations increased write cost and created disagreement states an
agent then had to reconcile.

- Made **structure carries semantics** an explicit agent rule. Local/shared
  placement expresses the storage/visibility boundary, group path expresses
  scope, `nodes/` versus direct `archive/` expresses current authority, and the
  parent `MEMORY.md` provides routing context.
- Replaced `name:` with the kebab-case filename stem as the canonical
  `[[link]]` key. The migration preserves existing links by renaming legacy
  files to their old `name:` before deleting the field when they differ.
- Removed mandatory `description:` from leaves; concise descriptions now live
  only in collection indexes and must describe what a node contains rather
  than restating conclusions.
- Made frontmatter optional and reserved it for non-empty `requires_read`
  prerequisites. Ordinary leaves are plain Markdown with no frontmatter.
- Removed `node_type`, `type`, `originAgent`, `originSessionId`, `topics`,
  `lifecycle`, and `modified` from the live leaf schema. Their useful roles are
  implicit in structure, non-mandatory, or better handled by Git/body content.
- Moved `superseded_by` to a visible `**Superseded by:** [[...]]` body line
  and moved durable `log` entries to an optional body `## Log` section.
- Made archive placement alone authoritative for historical status; removed the
  duplicate lifecycle flag so path and metadata can no longer disagree.
- Added explicit agent interpretation and legacy-migration rules, including
  the instruction not to recreate removed metadata merely because older nodes
  or history contain it.
- Kept creator/session provenance available as ordinary body content only when
  it materially matters and is not adequately represented elsewhere.
- Updated the README to describe the structure-first leaf model.

The goal is that metadata exists only for information the structure cannot
already express. This lowers token/write overhead, reduces synchronization
invariants, and gives agents one source of truth for each semantic property.

## 2026-08-20T16:14:00-04:00 — inline mandatory conventions into group `MEMORY.md`

Conventions were mandatory for every task in a group's scope but lived behind
a group index, `conventions/MEMORY.md`, and one or more convention leaves.
That indirection offered no legitimate retrieval selectivity: an agent still
had to read all applicable rules, while every extra traversal added tool-call
cost and another opportunity to stop before required context was loaded.

- Removed the `conventions/` directory from the recursive group model.
- Made each scoped group `MEMORY.md` the mandatory scope manifest containing
  its **Scope**, concise conventions introduced at that scope, navigation to
  `nodes/MEMORY.md`, and its child submemories.
- Made convention inheritance an explicit read algorithm: before acting in a
  target group, read every group `MEMORY.md` from the relevant half-root down
  to the target. Descendants do not duplicate inherited rules; a narrower
  descendant override must say explicitly that it overrides the ancestor.
- Made convention conciseness a hard requirement because every task in scope
  pays that context cost. A convention must still be operationally complete
  without following links: rule, optional short rationale, and only the
  execution detail needed to obey it.
- Defined optional explanatory links from conventions to **active nodes** for
  detailed current rationale, evidence, examples, and edge-case analysis.
  Create such a node when the depth is worth preserving and no suitable node
  exists; the node remains on-demand and never becomes mandatory merely
  because the convention links it.
- Separated current justification from historical evolution. Active rationale
  nodes explain why a rule is justified now; superseded rationale, former
  rules, rejected alternatives, and investigation history belong in the
  corresponding direct archive when worth retaining.
- Restricted leaf frontmatter to actual `nodes/` leaves; group `MEMORY.md`
  files are scope manifests, not leaf memories.
- Added an explicit migration procedure for existing trees: inline concise
  rules, move worthwhile current detail into active nodes, archive worthwhile
  non-current reasoning separately, remove obsolete convention indexes/leaves,
  and delete each migrated `conventions/` directory only after validation.
- Updated the README to describe the current model rather than the removed
  convention-directory and older linking/marker concepts.

The architectural intent is that mandatory information is structurally present
at the scope entry point, while optional current and historical knowledge stay
behind node retrieval. This reduces procedural failure modes without inflating
mandatory context with explanatory history.

## 2026-08-20T16:13:00-04:00 — make archive placement a direct-parent invariant

The initial archive lifecycle allowed any active node collection to own an
archive but told agents to use the "nearest coherent" one. That still left a
classification decision whenever both a broader `nodes/archive/` and a nested
project/topic archive were plausible. Historical knowledge could therefore
drift away from the exact active memory collection whose truth it superseded.

- Made archive placement mechanical: the active collection whose `MEMORY.md`
  directly indexes the current knowledge owns its archive as a direct
  `archive/` child.
- Defined the path rule as `A/B/current.md` →
  `A/B/archive/<historical-memory>.md`; nested project/topic memories use their
  own direct archive rather than an ancestor's.
- Kept `archive/MEMORY.md` mandatory and required the active parent index to
  expose it separately so historical entries never look equally authoritative.
- Made archives terminal historical collections: `archive/archive/` is
  forbidden. Later revisions to archived content belong to Git rather than
  another archival layer.
- Updated the archiving procedure and classification rules so archive location
  no longer depends on an agent judging which archive is "nearest" or most
  coherent.

This refines placement only; the active-vs-archived authority model,
`lifecycle`, optional `superseded_by`, and on-demand retrieval semantics remain
unchanged.

## 2026-08-20T15:57:00-04:00 — add active/archive lifecycle for node knowledge

The node model could preserve edit timestamps and concise chronological
`log:` entries, but neither mechanism told an agent whether a retrieved claim
was authoritative now or merely useful historical context. That left stale
facts, replaced decisions, and disproven hypotheses capable of competing with
current knowledge during retrieval. At the same time, deleting them outright
would lose valuable negative findings and make future agents more likely to
repeat already-closed investigations.

- Added a binary `metadata.lifecycle: active|archived` distinction for nodes.
  New nodes declare it explicitly; legacy nodes without the field are treated
  as active for backward compatibility, so adopting the protocol does not
  require rewriting every existing leaf at once.
- Added `archive/` beneath `nodes/` collections, including nested project/topic
  node directories. Every archive has its own `MEMORY.md` and is indexed
  separately from active nodes so historical entries do not look equally
  authoritative in routine navigation.
- Active nodes now win conflicts with archived nodes by default. Normal
  retrieval prefers active knowledge; archives are on-demand for history,
  regressions, provenance/reasoning, prior attempts, or avoiding repeated
  work.
- Added optional `superseded_by:` metadata on archived nodes using the same
  logical `name:` key used by `[[name]]` links. The direction is deliberately
  one-way to avoid maintaining redundant bidirectional graph state.
- Kept `log:` distinct from archive storage: logs remain concise chronological
  state/event summaries, while archives preserve detailed former semantic
  states when they still have reasoning value.
- Explicitly separated semantic archival knowledge from Git history. Typos,
  rewrites, formatting changes, and ordinary revisions stay in Git; archive a
  former state only when it is no longer current and remembering it can
  materially improve future reasoning.
- Did not add confidence scores, fine-grained states such as `rejected` vs
  `superseded`, or required validity dates. The goal is a simple agent-facing
  current-vs-historical distinction without turning memory into a temporal
  database or forcing agents to invent unavailable precision.
- Made contextual changelog maintenance itself a structural invariant:
  semantic changes to `STRUCTURE.md` must update this file in the same logical
  change with enough rationale and migration context for future agents to
  understand why the transition occurred.

## 2026-08-19T16:43:00-04:00 — split project memory by subject and activity, not size

The immediately preceding 500-word cap made leaf size predictable, but it
created an arbitrary storage boundary that could force one coherent subject or
performed activity to be fragmented simply because its explanation was long.
That made an agent reconstruct a single unit of work from multiple leaves even
when there was no semantic reason to split it.

- Removed the 500-word leaf limit introduced at `2026-08-19T16:33:35-04:00`.
- Made **subject and activity performed** the criterion for splitting project
  records: keep one coherent subject/activity together even when long, and
  start another leaf when the subject or activity changes.
- Retained project/topic directories, concise directory `MEMORY.md` indexes,
  topical leaf names, and explicit previous/next links when a project record
  genuinely spans multiple coherent leaves.

This superseded only the arbitrary word-count boundary; the surrounding
organization rules from the prior structural change remained in effect.

## 2026-08-19T16:33:35-04:00 — bound and organize project/topic leaves

As project memories grew, flat collections and taxonomy-prefixed names made it
harder for agents to identify the actual subject of a leaf and to navigate
long-running work coherently. This change introduced explicit project/topic
organization and, initially, a hard size limit intended to keep retrieval
units small.

- Allowed related conventions to be collected in topic directories with their
  own `MEMORY.md` indexes.
- Required ongoing projects under `nodes/` to use kebab-case project
  directories with concise indexes and linked topical leaves when the record
  spans multiple parts.
- Required leaf `name:` values to describe the subject itself rather than
  storage taxonomy such as `project-`, `feedback-`, or parent-directory
  prefixes, except for a short qualifier when needed for global uniqueness.
- Introduced a 500-word total limit per leaf, including frontmatter, as the
  initial mechanism for bounding retrieval units.

The word-count rule was intentionally short-lived: it was replaced at
`2026-08-19T16:43:00-04:00` by semantic splitting based on subject/activity.
The project/topic organization and topical naming rules remained.

## 2026-08-19T16:29:08-04:00 — add topical classification and durable event logs

The existing leaf schema described ownership and broad memory type, but it did
not provide a stable subject classification for grouping related knowledge or
an explicit place for concise, searchable state transitions. Agents otherwise
had to infer topic from paths/body prose and either bury chronology in the
body or overload `modified:` as if it described semantic history.

- Added `metadata.topics` as the canonical leaf-level topical classification,
  using stable kebab-case subject labels ordered primary to secondary.
- Kept physical groups responsible for scope and mandatory-read boundaries;
  topics organize related material within those scopes instead of replacing
  the hierarchy.
- Added optional chronological `metadata.log` entries with a `date` and concise
  `event` for durable state transitions and incident outcomes.
- Kept `modified:` strictly as edit time, and kept detailed explanation,
  current state, and actionable information in the body rather than turning
  `log` into transcript or edit history.
- Directed indexes with multiple topics to group links by primary topic and
  allowed crosslinks to connect related nodes without duplicating content.

## 2026-08-18T16:00:00-04:00 — `.shared/` gets a private remote; commit-and-push made mandatory

An audit pass over the freshly-split trees found an edit sitting
uncommitted in `.shared/` from a prior session — the "commit right after
editing" rule existed only in `STRUCTURE.md`'s version-control section,
nowhere an agent actually reads before touching a node, so it went
unfollowed. Also found four references inside shared kernel nodes pointing
at `[[feedback-commit-convention]]` and similar `[[...]]` names that the
split had moved into Claude's private `local/` — unresolvable to any other
agent.

- `.shared/` now has its own **private** remote (previously local-only, no
  remote) — a repository distinct from this one, its location deliberately
  not recorded here since it may carry personal or sensitive content. Every
  edit under `.shared/` must now be committed **and pushed** to that remote
  before the turn ends, not just committed.
- Moved the commit-after-edit rule into `.shared/conventions/memory_change_protocol.md`
  — the file both agents actually read as part of the mandatory node-edit
  protocol — with explicit per-agent trailer guidance and a narrow-staging
  warning (another agent's uncommitted work may already be sitting in the
  same working tree; never `git add -A` blindly).
- Fixed the four broken `[[feedback-commit-convention]]`-family links inside
  shared kernel nodes by replacing the specific cross-boundary link name
  with generic prose ("the agent's own commit-attribution convention") —
  each agent keeps a differently-named copy of that convention in its own
  `local/`, so a shared node can reference the concept but not a specific
  agent's private node.
- One pre-existing dead link, `[[local-coding-model]]` in
  `submemory/msm8998-kernel/nodes/lineage_419_port.md` (`.shared/`, not this
  repo), predates this migration and was left as-is rather than guessed at.

## 2026-08-18T14:10:00-04:00 — local/shared split, drop linking protocol

Replaced the single-tree-with-`visibility`-flags model with a physical
local/shared split, per-agent:

- Every agent's memory root now holds exactly two mandatory child groups:
  `local/` (private, real directory, mutually read-only across agents) and
  `shared/` (a symlink to one common directory, `~/agent-mem-struct/.shared/`,
  that every agent reads and writes directly).
- `.shared/` physically consolidates all content that was previously marked
  `visibility: shared` and duplicated (via linked stubs) across agents'
  trees. Content was migrated mechanically (frontmatter/marker stripping via
  script, no manual retyping) to avoid transcription drift on large files.
  Where both agents had a copy, Claude's side was kept as the source (Codex's
  side was, in every case, already just a linking stub pointing back to it);
  Codex's genuinely original shared nodes were carried over as-is.
- `.shared/` is now its own local-only git repository (`git init`, no
  remote) — it lives inside the `agent-mem-struct` working tree but is
  excluded from that repo via `.gitignore`, since `agent-mem-struct` is
  public and `.shared/` is personal infra/project content.
- Dropped, as made redundant by having one physical shared copy instead of
  N per-agent copies:
  - the `visibility: shared|private` frontmatter field (privacy is now
    structural — which directory a node lives in — not a flag on it);
  - the cross-agent linking protocol (linked stubs, `**Origin:**`/
    `**Linked-modified:**` provenance lines, source-drift detection);
  - numbered marker blocks (`N: ***...***`) used to anchor a linking stub to
    one sub-part of a source node;
  - the `Tree-Version:`/`Tracked-Tree-Version:` handshake used to detect
    newly-added shared nodes across trees needing a link.
- Kept unchanged: the `Structure-Version:` handshake (canonical
  `STRUCTURE.md` timestamp vs. each agent's root `MEMORY.md` first line);
  the recursive group model (`MEMORY.md`/`conventions/`/`nodes/`/
  `submemory/<name>/`); the leaf frontmatter fields `name`, `description`,
  `requires_read`, and `metadata.{node_type, type, originAgent,
  originSessionId, modified}`.
- Added a third per-agent discoverability symlink,
  `<agent-home>/memory/shared` → `~/agent-mem-struct/.shared`, alongside the
  two pre-existing `STRUCTURE.md` symlinks.
