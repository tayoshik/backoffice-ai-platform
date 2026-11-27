#!/usr/bin/env python3
"""Reconstruct a traceable English narrative edition from grounded T125 scenario inventory.
This is an editorial adaptation, NOT a paragraph-for-paragraph machine translation.
Source file is preserved verbatim and every heading is mapped to a source identifier.
"""
from pathlib import Path
import re, hashlib, json, html, zipfile, sys, collections
P=Path(__file__).resolve().parent
SOURCE_SHA='4453e71105b711f68d21d1dc4b855c6125b177b4cc5cea04c3f4d9a3dcc2cc1f'
SOURCE_CHARS=278801
source_sha=SOURCE_SHA
# The English-only repository does not track the original Japanese text.
# Optional source verification can be enabled with T126_JA_SOURCE=/path/to/original.
import os
source_path=os.getenv('T126_JA_SOURCE')
if source_path:
 original=Path(source_path).read_bytes()
 assert hashlib.sha256(original).hexdigest()==SOURCE_SHA, 'Provided T125 source hash changed'
 assert len(original.decode('utf-8'))==SOURCE_CHARS, 'Unexpected T125 source length'

# Department, three characters, source document, episode, novice task, registrar task,
# manager decision, risk, and corrective action. All incidents originate in the T125 story.
D=[
('Human Resources','Risa Kobayashi','Akihiko Nakamura','Keiko Sato','recruitment evaluations and pre-joining instructions','a withdrawn candidate and a new hire had the same name in a folder','identify the correct insurance-paperwork deadline','match candidate IDs and revision dates, not names alone','approve a separately prepared guidance document and decide retention','expose a withdrawn candidate\'s interview notes and health details','separate recruitment records from onboarding guidance'),
('Labor Relations','Eri Tamura','Daichi Okamoto','Toshiyuki Fujiwara','attendance corrections and parental-leave guidance','a night-shift attendance correction and a parental-leave request arrived together','find the applicable application date without reading another employee\'s records','reconcile the shift period, request date and revision history','determine which date may be communicated and approve an exception','reveal a named employee\'s attendance and benefit history','separate generalized procedure from individual employee evidence'),
('Accounting','Saki Miyamoto','Tetsuya Ogawa','Rie Hashimoto','invoices and monthly closing checklists','two invoices appeared to share an invoice number','verify the correct tax treatment and invoice reference','compare supplier identity, tax basis and invoice version','decide whether the closing entry must remain on hold','post an incorrect amount or treat a duplicate invoice as new','obtain supplier clarification and preserve both originals'),
('Finance','Haruka Takagi','Kenta Aoki','Maki Ishikawa','cash-flow forecasts and lender briefing papers','the expected month-end receipt changed after the prior-day forecast','find the latest confirmed incoming-payment date','reconcile assumptions and actual bank confirmations','decide whether the liquidity forecast can be approved','present an estimate as settled cash','publish a clearly labelled revised forecast after confirmation'),
('Corporate Planning and Management Accounting','Yuto Maeda','Yuka Morita','Makoto Watabe','business plans and departmental variance reports','a departmental sales forecast accidentally included already-booked actuals','find the correct reporting-period definition','separate projected and actual values before registering the report','decide whether to defer a steering-committee decision','double-count revenue in the monthly management report','issue a corrected version retaining the prior calculation trail'),
('Investor Relations','Rin Shimizu','Kosuke Iguchi','Chihiro Matsui','earnings-presentation scripts and disclosure drafts','the earnings-call start time changed but the old script remained available','locate the approved event time and public wording','compare publication status, event time and draft revision','approve only the legally reviewed publication version','circulate material disclosure before the release decision','withdraw the obsolete draft and confirm the authorized release'),
('General Affairs','Mayu Saeki','Shuichi Murakami','Tomoko Makabe','company regulations and bulletin ZIP archives','an obsolete bulletin and a training video entered a policy ZIP candidate set','read the published employee notice, not unapproved archives','remove the unsupported video and identify old-versus-current notices','approve access to a specific regulation and keep the intake count honest','equate selected files with received files or expose private approval notes','rebuild the allowable archive and reconcile accepted child documents'),
('Procurement and Sourcing','Nao Nishimura','Kazuto Fukushima','Yuki Ono','supplier agreements and quotation comparisons','two quotations for the same part had different delivery dates','look up only the authorized delivery requirement','compare quotation versions, supplier IDs and delivery terms','decide which quotation may support a renewal decision','use a stale price or share supplier-confidential terms','request a corrected quote and document the chosen version'),
('Executive Secretariat','Akane Yoshida','Yusuke Kato','Shiho Kuroda','board-minute drafts and executive schedules','a board meeting was rescheduled while the minute draft retained the old time','confirm the permitted meeting schedule','compare the diary update with the draft minutes','approve the correction and restricted circulation list','leak draft board deliberations through a search result','replace the erroneous time and preserve the approval history'),
('Legal','Yui Takeuchi','Takashi Kondo','Ryoko Miura','nondisclosure agreements and litigation evidence','a counterparty NDA existed in both pre-signature and executed copies','find the approved contract effective date','distinguish signed from unsigned and track the source version','decide which evidence may be cited or disclosed','treat an unsigned draft as an executed agreement','freeze the evidence reference and correct the contract index'),
('Compliance and Risk Management','Ai Watanabe','Masaki Sakamoto','Atsuko Kamiya','whistleblower intake records and incident analyses','an incident attachment revealed clues to the whistleblower\'s identity','find a sanitized incident-procedure summary','mark identity-bearing evidence and exclude it from broad circulation','decide whether the proposed briefing is appropriately redacted','reidentify a protected reporter from metadata or snippets','prepare a separate approved summary without identities'),
('Internal Audit','Anna Suzuki','Yohei Otsuka','Masato Yamaguchi','audit workpapers and remediation evidence','a supposedly closed audit finding lacked a signer\'s approval','check what proof is authorized for a follow-up','trace the action owner, evidence version and missing sign-off','refuse closure without adequate independent evidence','mark a finding closed merely because a file exists','return the item to its owner and retain the audit finding open'),
('Information Systems','Naoya Matsumoto','Manami Hayashi','Hirofumi Koizumi','configuration changes and recovery runbooks','after a Worker stopped, a settled job appeared to be queued again','review an approved incident notice, not private job payloads','reconcile queue state, lease fencing and completion markers','authorize a controlled restart only after consistency checks','run the same side effect twice after a retry','reclaim expired work without reapplying a committed result'),
('Business Process Improvement','Misaki Ito','Sho Nagai','Masayuki Honda','workflow revisions and cross-team improvement proposals','several departments had incompatible approval steps','identify which approved step applies to her own group','record common steps separately from department-specific exceptions','approve a revised flow without overriding another department\'s controls','declare all exceptions resolved by a one-size-fits-all template','publish a reviewed common flow with explicit exception branches'),
]

# REQ id | department index (1-14) | English title | case-specific dilemma |
# successful action | alternative | failure/abuse | remedy/recovery.
R_raw=r'''
001|7|Single and multiple-file uploads|an urgent notice is mixed with one thousand internal approval papers|register the urgent notice separately and count accepted documents by receipt ID|the office asks for later files to join the existing batch|a browser selection is mistaken for server acceptance|compare client selections with server receipts before a restart
002|8|Archive and folder import|a supplier ZIP contains separate folders and overlapping basenames|verify every child and count it once, never including the archive wrapper in child totals|someone wants to search using the original folder labels|a parent-directory path, encrypted child or nested ZIP appears|reject the entire unsafe archive and request a corrected one
003|3|Supported document formats|closing papers mix TXT, DOCX, XLSX, PDF and legacy Office|separate successfully extracted DOCX/XLSX content from archive-only PDF/DOC/XLS|an analyst requests figures from a PDF that was accepted but not read|a forged extension conceals a different file type|record extraction unavailable and send the original to an authorized reviewer
004|13|Size and intake-count limits|a 25 MiB training video appears inside a regulation upload set|reject the unsupported video and accept eligible files within the local 8 MiB cap|the office asks for hundreds of MiB files in future|the upload exceeds size limits or the backlog reaches its 2,000 waiting-item guard|return a bounded refusal, protect accepted receipts, and plan chunking separately
005|10|Character encoding and layout analysis|a legal contract table reads as a disconnected paragraph|extract only the layout and encoding actually supported|the requester needs the relationship between a cell and a contract condition|an inferred text order changes the meaning of an obligation|quarantine the interpretation and request an authorized source review
006|4|Duplicate detection and version control|two forecasts share a filename but not the same numbers|compare a department-scoped digest and the effective revision|a genuine revision needs to coexist with the old forecast|a name collision is treated as identity, erasing a correction|record the new version separately and keep original evidence
007|6|Metadata assignment and bulk changes|one investor document has a different release date from the others|edit only explicitly selected fields after previewing the proposed batch|the team asks to update publication year for an archive group|a bulk action changes an unreleased draft to published|roll back or correct the affected metadata with a traceable audit
008|7|Upload progress and state tracking|a meeting starts while intake still has unacknowledged files|report selected, transmitted, accepted, processed and failed counts separately|a manager needs a status at a fixed time|the browser closes before outstanding files have been submitted|reconcile receipts, not guesses, when the user returns
009|2|Continue after partial failure and retry|one damaged attendance file appears among one thousand entries|keep 999 good items progressing while marking the failed one|the employee corrects only the damaged member|a retry loops forever or hides the exception|apply a bounded retry policy then expose a terminal failure
010|12|Secure original-file custody|an audit preview exists but its source cannot be located|bind every derivative to a verified source identifier and checksum|the source must move into a different approved storage tier|a derivative is accepted with no identifiable original|stop reliance on the derivative until source provenance is restored
011|8|Malware and unsafe-file scanning|a supplier wants an urgent quote reviewed before antivirus approval|separate ZIP structural screening from genuine Defender verdict|a safe archive structure still contains a malicious attachment|a synthetic test marker is mistaken for a production scan|hold the item and require signed, generation-bound enterprise scan evidence
012|1|Logical deletion and physical erasure|expired recruitment records include a legal-hold case|mark eligible items for deletion only after hold and retention review|some files require legal preservation while peers can expire|a tombstone is mistaken for proof backups were physically erased|retain hold-bound files and record separate erasure verification steps
013|9|Randomized folder-hierarchy generation|a proposed path reveals an executive matter in plain folder names|design opaque, random directory levels without relying on obscurity for authorization|the owner needs a controlled way to locate a filed item|a visible folder label exposes a sensitive meeting name|redesign the map while retaining ACL checks and traceability
014|10|Randomized file-path generation|a long litigation filename would expose the case in a URL|use opaque source IDs and unpredictable storage keys in a future design|an auditor needs to trace the original filename privately|a guessed URL appears to reveal confidential metadata|invalidate guessable paths and keep the private filename map controlled
015|13|Path collision detection and reissuance|two test documents are assigned the same proposed random destination|check uniqueness before committing either storage mapping|a simulated collision forces the key to be drawn again|a later write would overwrite an unrelated original|reject the conflict, retry generation and preserve both originals
016|7|Filename-to-random-path mapping|one employee-visible name points at the wrong internal storage object|keep a protected, versioned mapping from display name to source key|the display name changes but the stored blob must remain stable|a mistaken mapping returns a different document|halt retrieval and repair the audit trail before any further access
017|3|Prevent access by guessing direct URLs|a stale URL to another team\'s invoice is circulated|reauthorize every read using document ACL, not possession of a URL|a legitimate same-team manager follows a bookmarked link|a foreign department guesses sequential document identifiers|return no document or metadata and retain a security audit event
018|3|Path-depth and length limits|an expense archive has over-nested folders|validate path components and configured length before storage|a customer supplies a deeply nested legal name|truncation silently makes two paths identical|reject or relocate safely and document the conversion
019|5|Separate storage paths for derived files|a board-summary extract does not match the current source revision|store source and derivative lineage separately|a revised source requires regeneration of one preview|an old summary overwrites the underlying original|keep both versions and invalidate outdated derivatives
020|13|Path migration and relocation|an old storage volume is scheduled for deletion before verification|copy, check checksums, and switch references only after evidence review|the migration must be paused between sites|a failed copy leaves a dangling source key|roll back the pointer and preserve original storage until verified
021|12|Detect and clean orphaned files|an object exists without any referencing document record|classify and investigate unreferenced objects before cleanup|a retired record still has a legally held object|an overzealous cleanup removes the only evidence copy|quarantine or retain until provenance and retention are resolved
022|10|Record storage-path change history|a litigation exhibit was moved but the destination is unexplained|log old path, new path, actor, approval and timestamp|a lawful migration creates several hops of history|a move bypasses the audit record|block publication of the new pointer and reconcile the chain
023|14|Cover all fourteen back-office departments|an acceptance inventory omits a department|compare the roster against all 14 names and owner roles|a new team is proposed in the planning meeting|one omitted department is mistakenly labelled tested|restore coverage evidence and assign a responsible reviewer
024|1|Three career-stage and role profiles|junior, experienced and manager readers interpret one policy differently|define novice guidance, registrar exception-handling and manager approval separately|a senior asks for the same text that a trainee receives|a manager-oriented instruction exposes restricted information to a junior|separate the audience views and preserve individual read authorization
025|7|Two summary lengths and levels of detail|one rule needs a quick answer and a full context note|treat a 256-character and a 5,120-character draft as distinct artifacts|the reader requests both versions for one source revision|the short note omits a necessary exclusion|mark the omission and link back to authorized source evidence
026|5|Manage up to eighty-four summary variants per document|one proposed report spans 14 teams, three audiences and two lengths|catalog each proposed variant by department, audience, length and source version|a manager wants only a subset of variants now|a planning row is counted as an AI-generated document|record planned versus generated states independently
027|6|Control the 256-character summary length|a short disclosure summary drops a key date|retain the legally material date before optimizing brevity|a regulator asks whether every exception fits into 256 characters|the character limit is met by deleting the essential qualifier|reject the draft as incomplete and return to cited source text
028|10|Structure the 5,120-character long summary|a legal contract contains intertwined conditions and exceptions|separate facts, exceptions, open questions and source anchors|the reader needs a structured section-by-section explanation|a fluent long draft implies an unverified legal conclusion|withhold approval and attach a source-specific review request
029|1|Audience and tone for first-year employees|a new hire cannot decode specialized insurance terminology|explain the action, deadline and contact without inventing a result|a novice asks whether a term is a legal prerequisite|the draft assumes knowledge the new employee does not have|add an authorized plain-language explanation and flag uncertainty
030|8|Audience and tone for ten-year staff|an exception known to senior buyers is missing from the handoff|write conditions, precedence and escalation steps for experienced staff|a buyer compares two supplier variations|a procedural exception is passed off as a universal rule|restore the exact exception threshold with approval reference
031|4|Audience and tone for department managers|confirmed and estimated cash amounts appear on one slide|present risk, unresolved evidence and decision options to the manager|a director requests a recommendation before bank confirmation|a projected amount is described as bank-verified cash|defer the decision until the evidence is labelled correctly
032|11|Separate department-specific prompt templates|one incident description yields competing interpretations across departments|design audience-specific instructions without merging confidential records|a manager needs a public-safe summary derived from a separate approved source|a general prompt exposes protected whistleblower identifiers|stop the draft and isolate data scopes and prompts
033|7|Select one department or all departments|General Affairs nearly emails a confidential regulation link to HR|design a separately approved HR guidance document, not cross-team access to the source|multiple departments request different policy explanations|sharing a private URL is treated as authorization|withdraw the link and route a new approved disclosure document
034|12|Prevent fabricated facts and retain evidence|a generated note invents an approval date absent from the source|require fact-level source anchors and explicit unknown states|the reviewer requests an answer without primary evidence|the system fills a missing approval date plausibly|reject the unsupported claim and request primary records
035|6|Length correction and retry policies|repeated retries fix characters but consume budget and hide omissions|enforce bounded edits with evidence checking, not length alone|the 256-character note remains too long after adjustment|a retry alters the meaning of a disclosure|stop the loop, preserve attempts and escalate the draft
036|10|Distinguish human edits from AI output|a lawyer corrects an inaccurate clause summary|retain author, version and provenance for manual and AI-produced text|a source revision triggers re-generation after human approval|the generator silently overwrites a lawyer\'s correction|keep both revisions and demand an explicit promotion decision
037|7|Start a batch after successful upload|documents sit idle because nobody pressed a second button|create a durable job only for a committed accepted document|a batch is sealed after many independent receipts|a job is emitted before source acceptance commits|reconcile the intake ledger and create only missing eligible work
038|13|Asynchronous queueing and distributed workers|a night-time backlog cannot block office web users|decouple accepted work from independently running processing|the queue becomes longer during a closing period|a second worker duplicates committed side effects|use fencing and idempotent state transitions before scaling
039|3|Scheduled and manually triggered reruns|Accounting must not generate extracts before the monthly close|stage future jobs behind an approved business time boundary|an owner requests a one-time authorized rerun|a job starts while source figures remain provisional|stop the schedule and require a verified close marker
040|10|Priority handling|an urgent contract competes with routine archive work|classify priority under an approved policy without starving routine work|the manager raises one legal-deadline item|a user assigns every document the maximum priority|reject unauthorized promotion and keep a fairness audit
041|5|Rate limits and API throttling|a proposed AI service begins rejecting bursts|pace retries within limits and record retry-after guidance|capacity recovers during off-peak hours|immediate retries multiply the outage|back off and preserve pending work without data loss
042|2|Idempotency of submissions and side effects|a response disappears just after a document is accepted|replay the same key and payload without duplicating the accepted item|the same key is reused with different content|two workers commit the same result|reject conflicting replay and use version-fenced outcome checks
043|8|Checkpoints and partial resumption|one supplier batch has 1,900 waiting items and 100 more are proposed|resume only unfinished jobs using persisted checkpoints and leases|the backlog reaches the local guard of 2,000 waiting entries|an expired worker writes after a successor claims the job|refuse stale fencing tokens and continue from durable progress
044|13|Detect timeouts and hung workers|one extraction job stalls while others are ready|watch lease age and progress without confusing slowness with success|maintenance interrupts a valid long job|a hung job holds ownership forever|allow bounded lease reclamation and record the retry reason
045|4|Track processing cost and token usage|a finance estimate is presented as if it were an invoice|separate forecast, measured usage and vendor-billed cost|the manager asks for a budget by document type|tokens for a failed generation vanish from cost totals|reconcile billable and attempted usage while stating confidence
046|12|Retain batch history and error logs|an audit trail for a failed item ends before a retry|retain attempts, reason codes and the final outcome|the reviewer asks for historical failures after a reprocess|logs are overwritten by the latest success|store the complete attempt chain without sensitive payloads
047|7|Notify users about batch outcomes|a colleague forwards an alert containing more than the recipient needs|send minimally revealing completion and failure notices|a batch completes during the night|an alert leaks private filenames or document content|redact and reissue the notification under approved channels
048|13|Maintenance windows and pause/resume controls|database servicing is scheduled during document processing|quiesce new claims and preserve accepted documents|a maintenance slot is extended unexpectedly|a worker continues destructive work across an unapproved stop|pause claims and restart from a proven checkpoint
049|10|Manual tag assignment and removal|a legal update-required tag disappears from a contract|record who added or removed the tag and why|a manager authorizes tag correction|an editor erases evidence of the prior tag|restore traceability and require approved manual changes
050|3|Tag vocabulary, hierarchy and categories|Accounting creates near-identical labels with different meanings|define canonical tag names and hierarchies|the team wants to merge obsolete categories|a merge silently changes downstream classifications|simulate impacts and preserve old-to-new mappings
051|14|Configure automatic tagging rules|a new policy rule may tag thousands of unrelated records|dry-run the proposed rule on an authorized sample|the owner wants a phased roll-out|misclassified items become searchable by the wrong cohort|block activation and review false positives before deployment
052|8|Keyword, regex and path-based tag rules|a single auto-renewal keyword matches unrelated contracts|test contextual matches, regex safety and exclusions|a path label should augment the content condition|an overbroad expression tags the entire archive|narrow the rule and record before/after matches
053|1|Metadata- and AI-based classification rules|an AI suggestion is proposed as final confidentiality classification|separate machine suggestions from approved labels|metadata indicates a higher restriction than a model prediction|an automated recommendation downgrades a sensitive record|keep the stricter classification until human approval
054|12|Combined AND/OR/NOT rule precedence|a misplaced parenthesis changes audit target counts|display grouped conditions and compare expected sets|a reviewer adds a NOT clause|operator precedence widens an authorized set|roll back the rule and test the boundary cases
055|6|Distinguish automatic, manual and AI-origin tags|an important tag has an unknown origin before publication|show source and decision history for every tag|manual approval replaces an AI suggestion|an automatic proposal is displayed as human-approved|restore origin labels and block premature release
056|10|Retroactive application when rules change|a new legal rule would reclassify three years of contracts|preview the affected versions and protect manual tags|the team wants to rerun only one year|retroactive processing erases manually curated exceptions|run a controlled differential update and retain prior history
057|3|Tag filtering, facets and bulk actions|a search facet count reveals supposedly hidden invoices|authorize counts and filter choices as well as documents|the accountant combines year and invoice category|a hidden document changes visible facet totals|exclude unauthorized data before aggregation
058|5|Tag-driven summary selection and display|an important-initiative tag is mistaken for approval to summarize|require source authorization before producing a tag-selected output|a manager asks for a specific approved strategy tag|a tag bypasses the original document ACL|stop generation and apply current authorization first
059|7|Identify unused and duplicate tags|regulation-update labels differ by one Japanese character|list candidates and confirm their actual business meanings|the administrator proposes merging unused values|a false duplicate merge changes saved searches|retain both tags pending human review and record the decision
060|11|Track tag change history|a restricted tag disappears without a visible reason|record before/after, actor, time and policy basis|a manager audits an old tag state|the latest view conceals a past downgrade|reconstruct the history and flag missing audit evidence
061|13|Store structured documents in NoSQL|one document metadata record grows with each enrichment|separate large binary content from queryable record metadata|new schema fields must coexist with earlier versions|a giant record exceeds partition or performance expectations|redesign document boundaries and check query impact
062|13|Partition-key and sort-key design|hot partitions threaten throughput and a dispatch notice may be lost|bind document and outbox entries within one logical partition for future atomicity|the service scales into different department partitions|a plain sequence of REST writes leaves an orphaned job|keep cloud readiness blocked until transactional batch is implemented
063|1|Schema evolution and flexible attributes|a recruitment qualification field is added mid-year|read old records without assuming the new field exists|the owner requests a migration of historical forms|an old client silently drops a new attribute|version the schema and validate backward compatibility
064|2|Optimistic locking and version numbers|a manager and registrar update one permission record concurrently|require the expected ETag or version before changing state|an older tab submits a delayed update|the stale update reverses an approved revocation|reject conflicting writes and ask the actor to reload
065|10|TTL, retention and archive generations|an automated expiry could erase material under litigation hold|check legal retention before applying TTL|a retention rule changes during a case|the oldest file is deleted despite a preservation order|suspend expiration and prove held copies remain recoverable
066|4|Fast single and compound queries|a financial filter yields slow and unstable page ordering|test index use and stable pagination under authorized scopes|the manager combines year and approval state|page boundaries leak or skip records|adjust indexing and page keys without changing the ACL
067|9|Full-text and keyword search|an executive draft still appears after read permission was revoked|reauthorize each candidate against the canonical document ACL|a user repeats a saved search after access changes|cached text exposes a now-restricted minute|discard unauthorized hits and rebuild stale indexes
068|12|Backup, restoration and point-in-time recovery|a recovery report says restored but omits the restored instant|test source versions, deleted items and recovery objectives|a manager asks for the last consistent checkpoint|a restored tombstone exposes previously deleted content|block reopening access until ACL and deletion state are reconciled
069|13|Read replicas and autoscaling|a month-end load proposal adds query replicas|test expected freshness, capacity and eventual consistency|the demand peak falls after close|a stale read shows revoked authorization|require authoritative reauthorization before disclosure
070|12|Consistency and missing-object checks|a source exists but no longer appears in a search result|compare Blob, record, outbox and index identities|a reconciler sees an unacknowledged delivery|an orphan or stale index is silently ignored|repair or quarantine the discrepancy with evidence
071|1|Authentication and single sign-on|a new employee confuses synthetic development login with Entra identity|document the real SSO requirement and test only synthetic roles today|a session expires during a batch review|an arbitrary development actor is accepted as a production user|block public access until enterprise identity proof is integrated
072|7|Role- and attribute-based access control|an outsider knows a document ID and asks to read it|allow author and same-department manager, plus explicitly granted same-team viewers|a manager grants one qualified colleague read access|a cross-department user receives document details or counts|deny the read and record a safe authorization event
073|10|Confidentiality levels and read restrictions|a board-facing contract has a blank confidentiality label|treat unknown sensitivity as restricted pending approval|a manager receives a proposed classification adjustment|absence of a label is interpreted as public|withhold access and escalate the classification review
074|13|Encryption in transit and at rest|an audit asks whether encryption settings prove safe data handling|verify transport and storage configurations with evidence|key rotation intersects long-lived batch work|an unencrypted path is used during fallback|halt transfer and record validated key and network boundaries
075|5|Prompt injection and secrecy protections|a reference document tells the future model to reveal another team\'s secrets|treat source text as data, not executable instruction|a proposed summary includes an external snippet|untrusted source instructions override authorized user intent|reject the unsafe result and test source isolation before deployment
076|12|Complete and tamper-resistant audit logging|a reviewer asks whether failed reads are logged|capture permitted, denied and administrative actions with safe correlation IDs|a long-running retry spans several attempts|a successful attempt erases failed evidence|retain immutable-grade traceability and note production WORM is unverified
077|13|Operational metrics and alerting|queue length spikes overnight without a clear failure signal|separate traffic surge, backlog age, errors and active worker health|the manager asks for a threshold-based alert|healthy metrics mask a stalled queue|design actionable alarms and test their delivery and access
078|13|Settings import/export and environment separation|test-environment settings are proposed for production|review and sanitize configuration before promotion|a department wants to copy rule presets between stages|synthetic secrets or endpoints cross the environment boundary|reject the bundle and use approved change management
'''

def parse_requirements():
 rows=[]
 for l in R_raw.strip().splitlines():
  v=l.split('|')
  assert len(v)==8, (len(v),l)
  rows.append((int(v[0]),int(v[1])-1,*v[2:]))
 assert [x[0] for x in rows]==list(range(1,79))
 return rows
R=[tuple(v.replace("\\'", "'") if isinstance(v,str) else v for v in row) for row in parse_requirements()]
assert [x[0] for x in R]==list(range(1,79))

prose=[]
def add(*chunks):
 for x in chunks: prose.append(x)

def para(s): add(s+'\n')
def heading(level,text): add('#'*level+' '+text+'\n')
def branch(i,label,body):
 add('**Scenario ('+str(i)+'): '+label+'.**\n\n'+body+'\n')

def cap(s): return s[:1].upper()+s[1:] if s else s

def local_status(n):
 partial={1,2,3,4,6,8,9,12,17,37,38,42,43,64,70,71,72,76}
 if n in partial:return '**Implementation boundary:** Development prototype covers only specified portions of this scenario. Enterprise behavior is not yet validated.'
 return '**Implementation boundary:** Future requirement / design exercise. The narrative is not evidence that this feature currently operates.'

heading(1,'BackOffice AI Document Management and Summarization — English Narrative Use Cases (T126)')
para('*A traceable English editorial adaptation of the T125 Japanese scenario document, not a certified sentence-by-sentence translation.*')
para('**Edition:** UC-NOVEL-T126-EN-2026-11-27. **Japanese source:** Original T125 editorial edition, preserved separately in the Project Library rather than tracked in this English-only repository. **Source SHA-256:** `'+source_sha+'`.')
heading(2,'A practical reading guide — one place for scope and limits')
para('The fictional company Aoba Corporate Services has fourteen back-office departments, three representative roles in each, and forty-two fictional staff members. This book follows seventy-eight requirement-specific episodes, forty-two role-based episodes, and eighty-four potential summary variants (14 departments × 3 roles × 2 lengths). Branches within a scene are alternatives rather than a claim that every event happened in the same sequence.')
add('| Category | Meaning in this edition |\n|---|---|\n')
add('| Local T118 implementation | Limited TXT/Markdown, DOCX and XLSX ingestion; archive-only PDF/legacy DOC/XLS; bounded ZIP processing; SQLite-backed receipts, queue/restart, development ACL and search. The 8 MiB request limit is distinct from the 2,000-member ZIP limit. |\n')
add('| Future design only | Genuine AI-generated 256/5,120-character summaries, PDF OCR, enterprise antivirus, production Azure Blob/Cosmos/Service Bus/Search integration, random object paths, advanced tags and formal resilience controls. |\n')
add('| Security access | The uploader and the manager of the same department may read. Another colleague in that department needs explicit per-document manager approval. Cross-department private-original sharing is prohibited. A separate public-safe release requires independent approval. |\n')
add('| Acceptance status | Real Entra ID, Azure data plane, Defender scanning, formal ST/UAT and enterprise security acceptance are unverified. **Formal ST: 0/20; release: NO-GO**. |\n')
para('This edition expresses each scenario in natural English with the same IDs, personnel, decision constraints, and substantive events, while condensing repeated Japanese narration. It is an **editorial adaptation**, so do not treat it as an attested line-for-line translation or a replacement for the Japanese source when exact wording matters.')
heading(2,'Opening scene — a thousand documents on a Monday morning')
para('On a Monday morning in April, Shuichi Murakami, an experienced registrar in General Affairs, arrives at his company laptop with three years of notices and contract-related materials awaiting intake. Mayu Saeki, a first-year colleague, is looking for an employee bulletin. Their manager, Tomoko Makabe, needs papers for a meeting that afternoon. Murakami does not promise that one thousand documents will be processed before lunch. First, he wants to distinguish files chosen on a computer from files the server has actually accepted.')
para('He opens “New Bulk Intake” and names a batch “April — Company Policy Review.” The illustrative candidate set consists of 300 TXT files, 200 DOCX documents, 200 XLSX workbooks, 100 PDFs and 200 children in a ZIP. That is one thousand **candidate documents**, not one thousand and one: the outer ZIP is not counted again as a child. Only accepted children enter the ledger. The dialogue is fictional; it must not be mistaken for a real employee session or an Azure acceptance test.')
branch(1,'A safe mixed batch', 'Murakami submits the 300 text files, 200 Word documents, 200 spreadsheets and 200 permitted ZIP children. This branch therefore involves 900 items. Each successful receipt becomes an individually traceable entry. He tells Makabe that limited text extraction and completing the downstream Worker job are separate milestones. “A receipt is not a grant of permission to read,” she reminds him.')
branch(2,'PDF and legacy Office material', 'When another 100 PDFs and old-format Office files enter the candidate list, the original may be accepted, but the local system cannot read their bodies. Saeki asks for an explanation of the contract terms; Murakami does not invent text from a document the parser has never extracted. The manager arranges an authorized human review and records OCR as work not yet implemented.')
branch(3,'An unsafe archive', 'One ZIP contains an encrypted entry and a path that attempts to escape the extraction directory. Murakami rejects the archive as a whole rather than counting selected children as successful. After consulting Information Systems he requests a corrected archive with a new idempotency identity. Structural ZIP checks do not establish a genuine antivirus clearance.')
branch(4,'Closing the browser', 'At the end of the day, Murakami leaves for a meeting. The Worker can continue processing items whose server-side receipt is committed, provided the process remains running. Files that never finished uploading remain on his computer. On Tuesday he reconciles accepted, pending, completed, review-required and failed counts before deciding what needs to be sent again.')
heading(2,'People and working materials')
for idx,(dept,nov,exp,mgr,doc,event,*_) in enumerate(D,1):
 para(f'**{idx:02d}. {dept}:** {nov} (first-year reader), {exp} (ten-year registrar), {mgr} (department manager). Principal materials: {doc}.')

heading(1,'Part I — Seventy-eight requirement-specific workplace stories')
para('These seventy-eight situations preserve the Japanese source case IDs. Their six alternate paths focus on intake or decision, a changed request, a specific failure, recovery, the manager\'s decision and later verification. The fictional outcome is an expected business process, **not** a formal ST PASS.')
for n,dept_idx,title,trigger,normal,variation,hazard,remedy in R:
 dept,nov,exp,mgr,doc,*_=D[dept_idx]
 heading(2,f'Case {n:02d} — {title} (REQ-{n:03d})')
 para(f'In April, {exp} of {dept} is reviewing {doc}. The immediate problem is specific: {trigger}. {mgr}, who is accountable for the department decision, wants an answer that separates established facts from work still in progress. {nov} may help only within an explicitly authorized document scope.')
 para(local_status(n))
 if n%4==0:
  branch(1,'Normal case',f'{exp} selects a controlled example, then records what the system accepted, what remains only a proposal, and which original version supports the decision. The intended action is to {normal}. {nov} receives the minimum information needed for the next task, rather than a blanket copy of the source.')
 elif n%4==1:
  branch(1,'Normal handling',f'With {mgr} aware of the scope, {exp} begins by tracing the source and its revision. The required business outcome is this: {cap(normal)}. A clean-looking screen alone does not prove that background processing or enterprise checks have finished.')
 elif n%4==2:
  branch(1,'An ordinary request',f'At the registration desk, {exp} confirms the relevant document identity before acting. In this case the team needs to {normal}. The resulting status must name a source and a real receipt instead of assuming that a selected file was already committed.')
 else:
  branch(1,'Expected path',f'{exp} asks what can be verified from the current record. The chosen procedure is to {normal}. The manager will not call the work complete unless the supporting source and the outcome can be distinguished in the ledger.')
 if n%3==0:
  branch(2,'A change of circumstances',f'Later, {variation}. {exp} treats the change as a new condition, checks whether the original authorization is still valid, and asks {mgr} to decide what may proceed. The branch does not retroactively rewrite the earlier receipt.')
 elif n%3==1:
  branch(2,'An additional request',f'Before the afternoon review, the department receives a second request: {variation}. Rather than folding it invisibly into the first transaction, {exp} checks its scope, source revision and authorization. {mgr} separates what can be approved now from what must wait.')
 else:
  branch(2,'An alternative condition',f'The next caller introduces a different business condition: {variation}. The documents may still be useful, but {exp} marks the new assumption explicitly and refuses to reuse the earlier decision without a second check.')
 if n%2==0:
  branch(3,'A risk becomes visible',f'The team then considers the failure mode: {hazard}. {exp} identifies the affected item or design boundary and stops the unsafe path. The original remains restricted; an unrelated accepted item must not be lost because of this exception.')
 else:
  branch(3,'An exception',f'{nov} notices a result that does not reconcile with the source. If {hazard}, the response must be a clear failure or hold, not a plausible-looking success. {exp} records the reason and avoids revealing private filenames, bodies or counts to an unauthorized requester.')
 branch(4,'Recovery or resubmission',f'At the next authorized work session, {exp} proposes the corrective course: {remedy}. The team distinguishes a new revision from a retry of the same submission. The record must show which original remained unchanged, which item was reprocessed, and whether the incident is still open.')
 branch(5,'Manager review',f'{mgr} reviews the decision because the department bears the operational risk: {hazard}. {exp} brings the source version, affected scope and any rejected attempts. The manager approves only the explicitly justified action; a file receipt, a preview, a future AI draft and a formal security acceptance are four different things.')
 if n%3==0:
  branch(6,'Later audit',f'A few days later, {exp} and {mgr} return to the same case. They check whether the proposed remedy—{remedy}—has independent evidence. If it remains a design objective, the outcome stays open rather than being entered into the product test results as a PASS.')
 elif n%3==1:
  branch(6,'Handoff to the next shift',f'Before leaving, {exp} writes down the source identifier, last authorized action and unresolved question. {mgr} verifies that the successor knows what was accepted and what was refused. The handoff does not enlarge anyone\'s reading permissions.')
 else:
  branch(6,'Revisiting the decision',f'The department reopens the case after the relevant business deadline. The lesson is not simply that the screen now appears normal; it is whether {normal}. {exp} retains any missing evidence as an explicit follow-up.')

heading(1,'Part II — Forty-two people, fourteen cases, three distinct responsibilities')
para('In the second April week, each department encounters one incident. The first-year colleague needs an approved answer, the ten-year registrar manages source integrity, and the manager decides on policy, retention or access. These are different moments within the same incident, not forty-two identical morning sessions.')
for i,(dept,nov,exp,mgr,doc,event,nov_task,exp_task,mgr_task,risk,resolution) in enumerate(D,1):
 heading(2,f'{dept} — one incident seen through three roles')
 para(f'The case begins when {event}. The affected materials are {doc}. {exp} registers and checks the evidence, {nov} follows the approved employee-facing instructions, and {mgr} remains responsible for any decision that broadens access or authorizes release.')
 roles=[('first-year reader',nov,6),('ten-year registrar',exp,6),('department manager',mgr,6)]
 for r,(role,person,_) in enumerate(roles):
  heading(3,f'Actor {(i-1)*3+r+1:02d} — {person}, {role}')
  if r==0:
   para(f'On the {"Monday Tuesday Wednesday Thursday Friday".split()[(i-1)%5]} of the second week, {person} receives a question about {doc}. The specific assignment is to {nov_task}. The case is complicated because {event}. {person} first asks whether the necessary original can lawfully be read.')
   branch(1,'Finding an approved reference',f'{person} checks the guidance document and the revision shown on the request. If an original belonging to {dept} is necessary, {mgr} must explicitly grant document-level read access before it can be opened. A filename or URL is not permission.')
   branch(2,'Two versions cannot be reconciled',f'{person} notices that the visible information does not match the current case: {event}. Rather than guessing which entry is correct, the junior colleague asks {exp} for the source identifier and the amendment date.')
   branch(3,'A tempting unauthorized shortcut',f'As the deadline approaches, an unrelated record appears useful. {person} remembers the risk: {risk}. The legitimate need to finish today\'s task does not override a denied ACL; the request goes to {mgr} without copying the protected text.')
   branch(4,'Receiving limited approval',f'{mgr} evaluates the request and, if warranted, grants access only to the necessary document within the department. {person} goes back to the original task—{nov_task}—and does not forward that permission to anyone else.')
   branch(5,'A corrected source arrives',f'On the next business day, {exp} reports the agreed remedy: {resolution}. {person} corrects any authorized guidance copied from the old version, leaving unresolved questions visibly open.')
   branch(6,'Ending the shift',f'{person} hands over the confirmed deadline or instruction, the authorized version and the open question. The final message does not paste confidential source content into an unrestricted email. It explains why {risk} must be prevented.')
  elif r==1:
   para(f'{person} prepares the registration work for {doc}. The immediate concern is {event}. Rather than asking a trainee to resolve the ambiguity, the experienced colleague takes ownership of the original and its version history.')
   branch(1,'Registering a reliable source',f'{person} compares incoming files, identifiers and update dates before submitting them. The work objective is to {exp_task}. Only committed receipts are recorded as accepted; text extraction and future AI summaries are different milestones.')
   branch(2,'Mixed formats',f'When the packet includes PDF or legacy Office files, {person} reports them as accepted originals with unavailable extraction, not as successfully analyzed text. Any DOCX or XLSX extraction is limited and does not evaluate formulas or unseen images.')
   branch(3,'Investigating the discrepancy',f'While comparing the candidates, {person} finds that {event}. The risk is that {risk}. The disputed item is held separately; the earlier evidence and receipt history remain available for an authorized review.')
   branch(4,'Resubmitting the corrected packet',f'{person} prepares a corrected record: {resolution}. A new version gets an explicit relationship to the former version, whereas a genuine identical retry uses its existing idempotency identity.')
   branch(5,'Escalating an access request',f'{nov} asks for the information needed to {nov_task}. As a registrar, {person} can explain the evidence but cannot unilaterally issue read grants. The request, document ID and purpose go to {mgr}.')
   branch(6,'The next shift',f'{person} summarizes which files were accepted, which could not be extracted, and what remains held for decision. The handoff lists the checks used to {exp_task}, rather than claiming that the entire packet has been signed off.')
  else:
   para(f'In the afternoon, {person} receives the evidence and exception log. The pending business decision concerns whether to {mgr_task}. The manager knows that {event}, so a simple count of documents cannot substitute for a business decision.')
   branch(1,'Reviewing the first request',f'{person} checks the identity and effective revision of {doc}, asks {exp} about the disputed evidence, and states precisely whether the current information is enough to {mgr_task}.')
   branch(2,'Sensitive material surfaces',f'Information relevant to {risk} enters the review. {person} does not allow the confidential details to become general guidance. The decision concerns a specific document and user, not blanket access for all forty-two personas.')
   branch(3,'The record changes',f'Before final approval, {exp} receives a newer record. {person} pauses the decision and asks for fresh evidence, because an authorization for a previous document version is not automatically valid for a newly revised conclusion.')
   branch(4,'A narrowly scoped ACL',f'When {nov} has a legitimate need to {nov_task}, {person} may authorize the minimum necessary same-department document. Cross-department private source access remains prohibited even if another team has a compelling business reason.')
   branch(5,'Approving the corrective course',f'{person} chooses whether to proceed with {resolution} and records the remaining condition. The manager separates a permitted human decision from a hypothetical future AI or Azure operation.')
   branch(6,'Closure and accountability',f'Before the handoff, {person} states what has been approved, what remains on hold, and who is responsible next. The incident cannot be called closed if {risk} could still occur from the unresolved material.')

heading(1,'Part III — Eighty-four prospective summaries and the people who would use them')
para('Every situation here describes a **paper design review** for a future AI summary. The local T118 prototype did not generate the narrative summaries. Each department has a separate original; eighty-four variants do not authorize a single hidden document to be shared throughout the company.')
number=0
for i,(dept,nov,exp,mgr,doc,event,nov_task,exp_task,mgr_task,risk,resolution) in enumerate(D,1):
 heading(2,dept+' — six prospective summary uses')
 for role,person,role_purpose in [('first-year',nov,nov_task),('ten-year',exp,exp_task),('manager',mgr,mgr_task)]:
  for length in [256,5120]:
   number+=1
   heading(3,f'Summary {number:02d} — {dept} / {role} / {length:,} characters')
   para(f'{person} is preparing for an April review of {doc}. The immediate task is to {role_purpose}. A designer proposes a {length:,}-character summary, but this is a draft specification, not a generated AI output. The underlying incident remains: {event}.')
   if length==256:
    branch(1,'Choosing what fits',f'{person} selects the one fact and next action needed for {role_purpose}. A 256-character limit is an editorial constraint, not permission to suppress a qualification or invent evidence.')
   else:
    branch(1,'Developing a structured view',f'{person} asks for headings that separate verified facts, exceptions, unresolved questions and precise source references. The 5,120-character plan should explain enough context for {role_purpose}, without pretending that lengthy prose makes a claim true.')
   branch(2,'A changed original',f'The group remembers that {event}. {person} decides whether the current draft still describes the correct source version. If an amendment changes the conclusion, the previous summary proposal is withheld until reviewed.')
   if role=='first-year':
    branch(3,'A missing fact',f'The trainee cannot verify the detail needed to {nov_task}. Rather than guessing, {person} leaves the unresolved item marked and asks {exp} for an authorized source reference.')
   elif role=='ten-year':
    branch(3,'A missing exception',f'{person} needs to {exp_task} but cannot find the exact supporting condition. The draft must not silently merge two revisions; it identifies the missing evidence and the person responsible for checking it.')
   else:
    branch(3,'A decision is not ready',f'Before authorizing {mgr_task}, {person} asks for the evidence and alternatives, and defers any approval that rests on an unknown source fact. A coherent-looking summary is not a decision record.')
   if length==256:
    branch(4,'Checking who may read it',f'The short form still derives from {dept} records. {person} may see it only if currently allowed to read the corresponding original; a summary excerpt must not expose restricted content or act as a substitute for a missing ACL.')
   else:
    branch(4,'Checking long-form disclosure',f'Because the longer draft could include names, exceptions and source excerpts, {person} requires an authorization recheck on every source reference. Another department cannot obtain the private original merely because the account requests a 5,120-character output.')
   branch(5,'Reusing the draft after a revision',f'On the next authorized business day, the department implements or considers the corrective step: {resolution}. {person} checks the prospective summary against the amended source and records whether reuse is permitted, blocked or awaiting review. No AI-generation success is inferred.')
assert number==84

heading(1,'Part IV — A fictional ten-business-day intake ledger')
para('These numbers are **scenario arithmetic, not measured performance or production UAT**. “Terminal” means the local story has reached an internal processing state, not that an AI summary was generated or antivirus and compliance approvals were achieved. The authors\' fictional cross-department totals are not visible to a General Affairs user through the actual development ACL.')
add('| Day | Accepted today | Terminal today | Review-needed today | Accepted cumulative | Terminal cumulative | Review-needed cumulative | Pending |\n|---|---:|---:|---:|---:|---:|---:|---:|\n')
ledger=[(900,600,40),(1100,950,50),(1050,900,55),(950,1100,80),(1200,1000,65),(850,1150,75),(1100,900,60),(950,1200,100),(1050,800,45),(850,1000,30)]
accepted=terminal=issues=0
incident=[
('an archive attempts to leave its extraction directory','rebuild the safe archive without touching accepted documents'),
('a rejected batch is resubmitted with a changed idempotency identity','compare the old receipt against the new source bytes'),
('a PDF containing an important qualification cannot be extracted','place the PDF on the authorized human-review list'),
('several workers recover from a stalled item','keep the original receipt and test fenced ownership before retry'),
('a department raises a priority request near the end of the week','authorize only the narrow urgent work while preserving fairness'),
('a maintenance window pauses new claims','restart from durable checkpoints rather than resending completed items'),
('a newcomer requests a document outside their own ACL','refer the request to the same-department manager and deny other departments'),
('a revised regulatory notice invalidates a draft explanation','mark every derived draft as provisional pending source reconciliation'),
('one audit trail lacks an intermediate retry record','hold the affected case as unresolved and compare durable logs'),
('a final committee requests a completion figure','report terminal, review-needed and pending counts separately'),
]
for day,(a,t,e) in enumerate(ledger,1):
 accepted+=a;terminal+=t;issues+=e;pending=accepted-terminal
 add(f'| {day} | {a:,} | {t:,} | {e:,} | {accepted:,} | {terminal:,} | {issues:,} | {pending:,} |\n')
add('\n')
assert (accepted,terminal,issues,pending)==(10000,9600,600,400)
for day,((a,t,e),(problem,response)) in enumerate(zip(ledger,incident),1):
 heading(2,f'Business day {day:02d} — a new constraint at the intake desk')
 dept,nov,exp,mgr,doc,*_=D[(day+5)%14]
 para(f'In the story, the day begins when {problem}. {exp} of {dept} must {response}. The department only sees its permitted local documents; the table above is a deliberately fictional editorial consolidation.')
 branch(1,'Morning receipts',f'The fictional company accepts {a:,} document children today. The registrar reports only committed, individually accounted-for receipts. Rejected archives and unsent files never increase the accepted total.')
 branch(2,'Unexpected condition',f'Once the new constraint is discovered, {mgr} separates decisions that can be made from those that must wait. {nov} receives only the authorized instructions relevant to the incident. Nobody writes a false completion entry to make the morning totals look better.')
 branch(3,'Evening processing',f'By the end of the shift, {t:,} items reach a terminal processing state, of which {e:,} still require review. The cumulative ledger shows {accepted:,} accepted and {terminal:,} terminal; {pending:,} remain pending for the next day.')
 branch(4,'Access request',f'A colleague from a different department asks for a link to {doc}. {exp} declines direct disclosure of the private source and directs the colleague to a separately reviewed public-safe communication route.')
 branch(5,'Continuity',f'{exp} hands off the incident—{problem}—with receipt IDs, source revisions and the unresolved checks. A stopped Worker needs supervision or an authorized restart; browser closure alone does not cancel server-accepted work.')
 branch(6,'Later decision',f'At the next review, {mgr} asks whether the proposed action—{response}—has been evidenced. The fictional figures are for workload reasoning and cannot be copied into the formal ST result ledger.')
para('**End of ten days:** 10,000 accepted = 9,600 terminal + 400 pending. The 9,600 terminal comprise 9,000 without a review-required marker and 600 that still need review. These categories do not prove AI summaries, Defender verdicts, real Azure connectivity or organizational sign-off.')

heading(1,'Part V — Fourteen cross-department requests without private-source sharing')
for idx,(dept,nov,exp,mgr,doc,event,nov_task,exp_task,mgr_task,risk,resolution) in enumerate(D,1):
 dest=D[(idx+2)%14][0]
 heading(2,f'Cross-team request {idx:02d} — {dept} to {dest}')
 para(f'{exp} is maintaining {doc} when a colleague from {dest} asks for information related to a planning meeting. The local team knows that {event}. A helpful response is possible, but the original belongs to {dept} and its existing ACL does not authorize cross-department reading.')
 branch(1,'Receiving the question',f'{exp} records the question and checks with {mgr} whether any non-sensitive conclusion can be shared. Acknowledging an inquiry is not the same as granting access.')
 branch(2,'Declining the source URL',f'The visitor offers to read the file directly. {exp} declines the link, and {mgr} does not create an exception to the cross-department prohibition.')
 branch(3,'Protecting secondary disclosures',f'{nov} asks whether a filename or count might be disclosed instead. The team checks for inference risk because {risk}; denying document text while exposing search counts would be insufficient.')
 branch(4,'Preparing a separate disclosure',f'{mgr} considers a newly authored, independently approved communication that omits protected material. {exp} documents its source and approval path. This is a future workflow proposal, not evidence that cross-team sharing is implemented in T118.')

heading(1,'Part VI — Sixteen moments in the life of one document')
para('Murakami uses a fully fictional plain-text handoff record. Makabe owns same-department access decisions; Saeki may read only after an explicit document-level grant. The following are separate “what if” scenes, not a claimed production test run.')
phases=[
('Submitting one document','The registrar obtains a real accepted receipt, which is different from extraction or preview readiness.'),
('Submitting the same content in a ZIP','A safe archive creates individual child entries; unsafe paths reject the entire archive.'),
('Closing the browser','Previously accepted documents remain in the server ledger; unsubmitted files do not magically arrive.'),
('Restarting a failed Worker','A controlled restart uses durable queue state; automatic production failover is not promised.'),
('Replaying a request','The same identity and bytes must not duplicate committed work; different bytes cause a conflict.'),
('Encountering a PDF','Original-file acceptance may succeed while text extraction stays unavailable.'),
('Trying an external document ID','The document and its metadata remain hidden from the other department.'),
('Granting same-team read access','The department manager gives Saeki a document-specific grant, not registrar or admin powers.'),
('Revoking a read grant','A saved URL or stale open tab does not authorize a new server read.'),
('Requesting a short summary','The development preview is not an AI-generated 256-character summary.'),
('Reading a hostile prompt in a file','Untrusted source text must not be elevated into system instructions in the future model.'),
('Registering a new source version','Old source lineage and previous decisions must remain traceable.'),
('Revising a tag','Future tagging must distinguish manual, rule-generated and AI-suggested provenance.'),
('Moving source storage','Future random-path and migration mechanisms must retain checksum and audit evidence.'),
('Restoring a backup','Future recovery must recheck tombstones, ACL and an agreed recovery point.'),
('Preparing for formal acceptance','One passed local simulation cannot be presented as completed Azure ST or UAT.'),
]
for i,(name,meaning) in enumerate(phases,1):
 branch(i,name,meaning)

heading(1,'Part VII — The eleventh business day: one new case, six decisions')
para('On the Monday after the two fictional weeks, Kazuto Fukushima receives a supplier ZIP containing a DOCX agreement, an XLSX quotation and a PDF inspection note. One ZIP child has an unsafe `../secret/prices.xlsx` path. The new case is **not** added to the ten-day 10,000-item ledger.')
for i,(title,note) in enumerate([
('08:55 — the unsafe archive','Fukushima rejects the archive as a whole and asks the supplier for a corrected submission. Ono marks the 09:30 renewal meeting as unable to rely on unchecked material.'),
('11:20 — the PDF limitation','The corrected archive enters the local intake, but the PDF remains extraction-unavailable. The legally significant qualification is sent for an authorized manual review.'),
('Tuesday — a request from Legal','Kondo from Legal wants to read the renewal clause. Purchasing does not share its private document URL; Ono considers a separately cleared extract.'),
('Wednesday — an apparent Worker retry','The job appears again after a Worker stop. Hayashi reconciles lease, version and receipt before anyone repeats a side effect.'),
('Thursday — a 256-character draft','The team draws a paper mockup of an eventual short summary and checks dates and exceptions. They do not claim that T118 generated it.'),
('Friday — the manager handoff','Ono records the outstanding PDF review, source access boundary and unverified cloud controls. The decision is left open until independent evidence arrives.'),
],1):
 branch(i,title,note)

heading(1,'Appendix — Complete requirement traceability')
para('Each item below is grounded in the T125 source\'s REQ identifier and title. The English title is editorially translated, with details supplied as an interpretive narrative, not a certified verbatim rendering.')
for n,_,title,*_ in R:
 para(f'- **REQ-{n:03d}** — {title} (Part I, Case {n:02d}).')
heading(2,'Status and provenance')
para('Japanese manuscript source: the separately preserved T125 source from the Project Library, pinned to the SHA-256 recorded above. The original is not tracked in this English-only Git repository.')
para('Source-derived facts: 78 cases, 42 fictional actors, 84 proposed summary variants, document ACL rules, format limitations, worker behavior and the fictitious ten-day ledger. Editorially re-created: English dialogue, most narrative connective text and some branch detail. **The EN file is a coverage-preserving English adaptation, not a full line-by-line translation.** Where exact Japanese wording is important, consult the preserved original.')
para('Editorial source note: the preserved T125 appendix contains unfinished phrases in its provenance and closing afterword. The English edition does not invent a missing Japanese continuation. Readers needing exact wording should consult the preserved Japanese source.')
para('No new Azure data-plane integration, genuine Defender scan, AI summary service, or formal acceptance test was executed for this document publication. **Formal ST 0/20, Release NO-GO.**')

en='\n'.join(prose).strip()+'\n'
assert not re.search(r'[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]',en), 'English edition includes Japanese script'
assert len(re.findall(r'^## Case \d{2} —',en,re.M))==78
assert len(re.findall(r'^### Actor \d{2} —',en,re.M))==42
assert len(re.findall(r'^### Summary \d{2} —',en,re.M))==84
assert len(re.findall(r'^## Business day \d{2} —',en,re.M))==10
assert len(re.findall(r'^## Cross-team request \d{2} —',en,re.M))==14
assert len(re.findall(r'^\*\*Scenario \(',en,re.M))==(4+78*6+42*6+84*5+10*6+14*4+16+6)
assert all(f'REQ-{i:03d}' in en for i in range(1,79))
OUT=P/'BackOfficeAI_T126_English_Use_Case_Narrative.md'
OUT.write_text(en,encoding='utf-8')
CSS='''<style>body{font-family:system-ui,Arial,sans-serif;max-width:990px;margin:36px auto;padding:0 24px;line-height:1.72;color:#243040}h1{margin-top:50px;border-bottom:2px solid #ddd;padding-bottom:9px}h2{margin-top:34px;color:#273f58}h3{margin-top:26px}p{margin:13px 0}table{border-collapse:collapse;display:block;overflow-x:auto;margin:16px 0}th,td{border:1px solid #cbd3dc;padding:7px 11px;min-width:60px}th{background:#edf0f4}strong{color:#1b405a}code{background:#f2f3f4;padding:2px 4px}nav{position:sticky;top:0;background:#fff;border-bottom:1px solid #ddd;padding:11px 0}nav a{margin-right:16px;color:#1f5c87} .scenario{padding:4px 10px;border-left:3px solid #bccfe1} @media print{nav{display:none}body{max-width:none;margin:0}}</style>'''
# Standard-library rendering of the English manuscript with a navigable chapter index.
def inline_markup(t):
 t=html.escape(t)
 t=re.sub(r'`([^`]+)`',r'<code>\1</code>',t)
 t=re.sub(r'\*\*(.+?)\*\*',r'<strong>\1</strong>',t)
 t=re.sub(r'(?<!\*)\*([^*]+)\*(?!\*)',r'<em>\1</em>',t)
 return t
parts=[];toc=[];in_table=False;numbered=0
for line in en.splitlines():
 if line.startswith('|'):
  if re.match(r'^\|[-:| ]+\|$',line):continue
  if not in_table:parts.append('<table>');in_table=True
  parts.append('<tr>'+''.join('<td>'+inline_markup(c.strip())+'</td>' for c in line.strip('|').split('|'))+'</tr>')
  continue
 if in_table: parts.append('</table>');in_table=False
 m=re.match(r'^(#{1,3}) (.+)$',line)
 if m:
  lvl=len(m.group(1));numbered+=1;ref=f'section-{numbered:04d}'
  parts.append(f'<h{lvl} id="{ref}">{inline_markup(m.group(2))}</h{lvl}>')
  if lvl<=2:toc.append((ref,m.group(2)))
 elif line.startswith('- '):parts.append('<p>• '+inline_markup(line[2:])+'</p>')
 elif line:parts.append('<p>'+inline_markup(line)+'</p>')
 else:parts.append('')
if in_table:parts.append('</table>')
nav='<nav><a href="#top">Start</a><a href="#toc">Contents</a><a href="#end">End</a></nav>'
toc_html='<div id="toc"><h2>Chapter index</h2>'+'<ol>'+''.join(f'<li><a href="#{rid}">{html.escape(name)}</a></li>' for rid,name in toc)+'</ol></div>'
htmlout='<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BackOffice AI T126 English Use-Case Narrative</title>'+CSS+'<body id="top">'+nav+toc_html+'\n'.join(parts)+'<div id="end"></div></body></html>\n'
(P/'BackOfficeAI_T126_English_Use_Case_Narrative.html').write_text(htmlout,encoding='utf-8')
manifest={'edition':'T126_EN_EDITORIAL_ADAPTATION','translation_type':'coverage_preserving_english_adaptation_not_line_by_line','source_sha256':source_sha,'source_chars':SOURCE_CHARS,'english_chars':len(en),'english_words':len(en.split()),'source_cases':78,'source_actors':42,'source_variants':84,'english_cases':78,'english_actors':42,'english_variants':84,'fictional_business_days':10,'cross_department_scenarios':14,'source_location':'external_Project_Library_T125_not_tracked_in_english_only_repository','english_sha256':hashlib.sha256(OUT.read_bytes()).hexdigest(),'english_html_sha256':hashlib.sha256((P/'BackOfficeAI_T126_English_Use_Case_Narrative.html').read_bytes()).hexdigest(),'real_sut_st_passed':0,'release_decision':'NO_GO'}
(P/'T126_TRANSLATION_PROVENANCE.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(manifest,indent=2,ensure_ascii=False))
