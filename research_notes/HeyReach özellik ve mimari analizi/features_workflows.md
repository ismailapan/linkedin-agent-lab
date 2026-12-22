# HeyReach (heyreach.io): features and user workflows

## What are the main modules?

### Takeaway
HeyReach is a multi-sender LinkedIn outreach platform built from these modules: sender accounts, lead lists and import, a visual campaign sequence builder, a unified inbox (Unibox), analytics, workspaces/agency tools, AI features (Copywriter, voice notes, auto-tagging) and integrations/API. Email steps hand leads to Instantly, Smartlead or EmailBison. Pages were accessed 2026-12-21; help-center pages show only relative "updated" stamps.

### Cited Findings

**Module map (navigation and objects)**
- Screens and permission areas: Dashboard, Campaigns, Leads, My Network, Find leads (rolling out), LinkedIn Accounts, Unibox, and Settings (Integrations and API, Notifications, Members, Blacklist, AI context, Billing/Credits). [Roles](https://help.heyreach.io/en/articles/11782284-how-to-invite-team-members-and-manage-role-based-permissions-in-heyreach); [Find leads](https://help.heyreach.io/en/articles/19007206-how-to-find-leads-in-heyreach); [Blacklist](https://help.heyreach.io/en/articles/16945555-how-to-use-the-blacklist-in-heyreach); [AI Copywriter](https://help.heyreach.io/en/articles/18537335-ai-copywriter-agent)

**LinkedIn accounts ("senders")**
- Two connection methods: session cookies, or email and password with optional 2FA key plus a PIN step. Connecting or syncing can take up to about 15 minutes. [Connect account](https://help.heyreach.io/en/articles/9877938-how-to-connect-my-linkedin-account-to-heyreach); [Account status](https://help.heyreach.io/en/articles/10461178-what-does-my-linkedin-account-status-mean)
- 10 sender statuses: Not Connected, Connecting, Not synced, Syncing, In x Campaigns, Available, PIN required, PIN expired, Wrong Credentials, Inactive Seat. Filterable by status, with Reconnect, Re-sync, Enter PIN and Re-activate actions. [Account status](https://help.heyreach.io/en/articles/10461178-what-does-my-linkedin-account-status-mean)
- Per-sender settings: daily action limits, inbox privacy, assigned AI voice. Accounts can be moved between workspaces. [Limits](https://help.heyreach.io/en/articles/9892903-how-to-configure-my-sending-limits); [Privacy](https://help.heyreach.io/en/articles/10461415-how-to-configure-inbox-privacy-settings-per-linkedin-account); [Voice V2](https://help.heyreach.io/en/articles/18337831-ai-voice-notes-v2-overview); [Account management collection](https://help.heyreach.io/en/collections/10421874-heyreach-account-management)
- Inbox privacy options: track only conversations started from HeyReach, or also import the past 30 days and track future LinkedIn conversations. Only the person who connected the account can change this. [Privacy](https://help.heyreach.io/en/articles/10461415-how-to-configure-inbox-privacy-settings-per-linkedin-account)
- Premium, Sales Navigator and Recruiter licences are recognised and filterable. InMail needs Sales Navigator on the sender. [Launch campaign](https://help.heyreach.io/en/articles/9877952-how-to-launch-your-first-campaign); [InMails](https://help.heyreach.io/en/articles/14742230-inmails-in-heyreach-limitations-credits-and-troubleshooting)
- The API account object exposes: active flag, active campaign count, auth validity, Sales Navigator and Recruiter validity, cooldown flags (search, connection request, connection note, InMail), and a limit plus maximum for follow, message, InMail, profile view, post like and connection request. [API reference](https://documenter.getpostman.com/view/23808049/2sA2xb5F75)

**Lead lists and import sources**
- Lists hold either people or companies. Each shows name, status ("Not in campaign" / "In X campaigns") and count. Search plus filters by type and campaign. [Leads screen](https://help.heyreach.io/en/articles/10475396-leads-screen-overview)
- List actions: Combine, Intersect, Exclude from list, Export to CSV (default columns only, no custom variables), Rename, Delete. [Leads screen](https://help.heyreach.io/en/articles/10475396-leads-screen-overview)
- People sources: LinkedIn search, Sales Navigator, LinkedIn Recruiter, Event attendees, Post reactors, CSV, HubSpot. Company sources: LinkedIn company search, Sales Navigator accounts. [Leads screen](https://help.heyreach.io/en/articles/10475396-leads-screen-overview)
- LinkedIn search: paste a URL or search by keyword and filters; up to 1,000 per import per sender; works with free accounts. [Search import](https://help.heyreach.io/en/articles/10476502-how-to-import-leads-from-the-linkedin-search-bar)
- Sales Navigator: paste the search URL; up to 2,500 per import per sender; import with the same sender that created the search. [Sales Nav import](https://help.heyreach.io/en/articles/9883246-how-to-import-leads-from-sales-navigator)
- Post reactors: paste the post URL; up to 10,000 per post import; commenters are not imported. [Post import](https://help.heyreach.io/en/articles/9888257-how-to-import-leads-who-reacted-to-a-specific-linkedin-post)
- Event attendees: the sender must be registered for the event; up to 1,000. [Event import](https://help.heyreach.io/en/articles/12127363-how-to-import-leads-that-attend-a-specific-linkedin-event)
- CSV: UTF-8, max 30MB, unlimited rows. Required columns are LinkedIn profile URL, first name, last name; rows missing any are skipped; Sales Navigator URLs are not accepted. Custom variables can be mapped. [CSV import](https://help.heyreach.io/en/articles/14741355-how-to-import-leads-from-a-csv-file-into-heyreach)
- Imports run in the background with progress and a Stop option (stopping a post or search import discards it). [Post import](https://help.heyreach.io/en/articles/9888257-how-to-import-leads-who-reacted-to-a-specific-linkedin-post); [Search import](https://help.heyreach.io/en/articles/10476502-how-to-import-leads-from-the-linkedin-search-bar)
- My Network: deduplicated 1st-degree connections across the workspace's senders, filterable by sender and keyword, selectable into a list. [My Network](https://help.heyreach.io/en/articles/9932923-my-network-1st-degree-connections)
- Leads can also come from Unibox, another campaign, the API, Clay and other integrations. A lead is never added to the same list twice. [Add to launched campaign](https://help.heyreach.io/en/articles/11657798-how-to-add-leads-to-already-launched-campaigns-in-heyreach)
- Find leads (rolling out from December 15, 2026): a 750M+ profile database (vendor figure). A plain-language query becomes editable filters; preview shows name, experience, location, URL; up to 5,000 per save (500 on trial); "exclude already saved" is on by default. No company search, Boolean/keyword search, emails or phones. Not for white-label or AppSumo accounts. [Find leads](https://help.heyreach.io/en/articles/19007206-how-to-find-leads-in-heyreach); [Announcement](https://www.heyreach.io/blog/heyreach-data)
- Find leads monthly save quota: trial 500 total; Growth 3,000 per seat; Micro Agency 30,000; Agency 60,000; Unlimited 80,000; then 1 credit per 10 leads. [Find leads](https://help.heyreach.io/en/articles/19007206-how-to-find-leads-in-heyreach)
- Blacklist (workspace-level): people by profile URL, email or full name; companies by page URL or name. Match status: Exact, Broad, Matching, Not found (retry). Limit 1,000 people and 1,000 companies; CSV up to 1,000 rows; API/MCP 100 per request; CSV export and bulk removal. [Blacklist](https://help.heyreach.io/en/articles/16945555-how-to-use-the-blacklist-in-heyreach)
- Email: one unified email field per lead (manual, enriched or HubSpot; most recent wins), with states No email, Manual, Enriched, Failed, Enriching. Enrichment costs 1 credit. [Email column](https://help.heyreach.io/en/articles/14997865-unified-email-column-how-is-a-lead-s-email-address-managed)

**Templates, personalization and AI**
- Sequence starting points: blank canvas, curated HeyReach templates (with copy counts and average connection/reply rates), a previous campaign, or a JSON file. Sequences can be exported as JSON. [Launch campaign](https://help.heyreach.io/en/articles/9877952-how-to-launch-your-first-campaign); [Campaigns screen](https://help.heyreach.io/en/articles/10493768-campaigns-screen-overview)
- Variables come from default LinkedIn fields and custom variables (CSV, API, Clay; names use letters, numbers, underscores; no count limit). An empty variable triggers the fallback message. A default variable wins over a same-named custom one. [Custom variables](https://help.heyreach.io/en/articles/9879182-how-to-import-and-use-custom-variables-in-heyreach)
- Message preview per lead with missing-data warnings (June 17, 2026). [New builder](https://www.heyreach.io/blog/new-sequence-builder)
- A/B message variants are chosen at random for connection notes, messages and InMails. [Sequence actions](https://help.heyreach.io/en/articles/10493916-what-kind-of-action-steps-can-be-used-in-heyreach-sequence)
- AI Copywriter (Beta; announced December 7, 2026): steps "Send AI connection note" and "Send AI message". A workspace "AI context" has a name, who you are, what you sell, differentiator (500 chars each), a 9-part ICP and optional extra text (1,000 chars). Per campaign: context, goal (300 chars), fallback, tone (Professional, Friendly, Direct, Enthusiastic), examples, rules (300 chars). [AI Copywriter](https://help.heyreach.io/en/articles/18537335-ai-copywriter-agent); [Announcement](https://www.heyreach.io/blog/ai-copywriter)
- AI Copywriter controls: preview on 3 sample leads; optional human-in-the-loop approval in Unibox > Tasks (approve, edit, use fallback, bulk); optional auto-send of the fallback after a wait (default 3 days). Max 5 AI steps per campaign with at most 1 AI connection note; every later message step on that branch must also be AI. [AI Copywriter](https://help.heyreach.io/en/articles/18537335-ai-copywriter-agent)
- AI Copywriter billing: 1 credit per lead per campaign, charged when the first AI message is sent; fallbacks free; 10 free previews per workspace per month (5 on trial), then 2 credits each. Not for white-label or AppSumo. [AI Copywriter](https://help.heyreach.io/en/articles/18537335-ai-copywriter-agent)
- AI voice notes (September 2026; V2 November 11, 2026, Beta): "AI voice from message" (script with variables, rendered in the sender's assigned voice) or one static recording; HeyReach-included or ElevenLabs voices; mandatory text fallback; script at least 3 words; preview reads first 250 chars. [Voice V2](https://help.heyreach.io/en/articles/18337831-ai-voice-notes-v2-overview); [V1 announcement](https://www.heyreach.io/blog/voice-notes-are-live)
- Auto-Tag: classifies a lead's first reply to a campaign message, InMail or voice note as Interested, Not Interested or Generic, 15 minutes after the reply; one tag per lead per workspace, newest wins; filterable, exported, available in API and webhooks. [Auto-Tag](https://help.heyreach.io/en/articles/14957953-auto-tag-automatic-lead-classification-in-heyreach)

**Unified inbox (Unibox)**
- Three panes: conversation list across all senders, thread, lead info (tags, email find/add, activity log of actions by workspace senders). [Unibox](https://help.heyreach.io/en/articles/9877943-unibox-screen-overview)
- Filters: sender, campaign, tags, auto-tags, message type (LinkedIn, Sales Navigator, Recruiter), last message from (All/Sender/Lead), archived. [Unibox](https://help.heyreach.io/en/articles/9877943-unibox-screen-overview)
- Conversation actions: reply as any sender (team collaboration), canned-message library, photo/video/file attachments, recorded voice notes (not via InMail), refresh from LinkedIn, archive, favorite, mark unread, tag, add to list, add to another campaign; bulk actions. Sending has a few seconds' delay. [Unibox](https://help.heyreach.io/en/articles/9877943-unibox-screen-overview)
- A Tasks tab holds AI drafts awaiting review. [AI Copywriter](https://help.heyreach.io/en/articles/18537335-ai-copywriter-agent)

**Analytics and notifications**
- Dashboard: workspace performance and sender performance. Cards: connection requests sent/accepted, first messages sent/replied, first InMails sent/replied, auto-tagged/Interested. Filters: date range, campaign, sender. Export CSV, PNG, SVG. [Dashboard](https://help.heyreach.io/en/articles/9877974-dashboard-overview)
- Campaign analytics: Steps (per-step Sent, Queued, Failed with reason and Retry/Reassign, Paused with Resume/Remove, step config), Leads (funnel Contacted > Accepted > Replied > Interested, preset filters, CSV export), Senders (per sender, date and licence filters). [Campaign analytics](https://help.heyreach.io/en/articles/9903249-campaign-analytics-overview)
- AI metrics: AI messages sent, fallbacks, AI connections sent/accepted, AI reply rate, delivery rate, plus a message-type filter (All/AI/Manual/Fallback). Voice: voice-note conversations and replies. [AI Copywriter](https://help.heyreach.io/en/articles/18537335-ai-copywriter-agent); [Voice V2](https://help.heyreach.io/en/articles/18337831-ai-voice-notes-v2-overview)
- In-app and email notifications (up to 3 addresses per event) include: multiple replies, disconnected sender / Sales Navigator / Recruiter, campaign finished, campaign needs more leads, campaign failed, lead tagged, and a network-setting error. [Notifications](https://help.heyreach.io/en/articles/12126425-how-notifications-work-in-heyreach)

**Workspaces, team, agency**
- Roles: Admin (everything incl. billing), Manager (all features in assigned workspaces; no billing, invites or workspace creation; can be an external user), Member (per-area View/Manage permissions for senders, leads, My Network, campaigns, Unibox, integrations, API, notifications; separate "reply from senders' inboxes" option). Permissions are screen-level, not per item. Campaign access implies view of senders and lists. [Roles](https://help.heyreach.io/en/articles/11782284-how-to-invite-team-members-and-manage-role-based-permissions-in-heyreach)
- Master View (appears with more than one workspace): cross-workspace dashboard and Unibox with a workspace filter. [Master View](https://help.heyreach.io/en/articles/11981678-master-view-every-workspace-one-screen-total-control)
- Agency features: client workspaces, shared seat pool, per-workspace seat limits, Manager role for client organisations, white-label (own domain and branding; Agency/Unlimited). [Plans](https://help.heyreach.io/en/articles/14741630-heyreach-plans-and-pricing-what-s-included-and-how-to-choose); [White-label](https://help.heyreach.io/en/articles/9903131-heyreach-whitelabel); [Account management collection](https://help.heyreach.io/en/collections/10421874-heyreach-account-management)

**Integrations, API, MCP**
- Native or documented: HubSpot, Salesforce, Clay, RB2B, Trigify, Slack, Zapier, Make, n8n, Pabbly, Albato, Cargo, Twain, Persana, Factors, Loopster, Instantly, Smartlead, SmartReach, Breakcold, Weezly. [Integrations collection](https://help.heyreach.io/en/collections/10421873-integrations-api); EmailBison [Announcement](https://www.heyreach.io/blog/emailbison-announcement)
- HubSpot (May 18, 2026): import static/dynamic lists as lead sources; log actions as activities and conversations as notes; 20 custom properties; configurable sync triggers. [HubSpot announcement](https://www.heyreach.io/blog/hubspot-integration-is-live)
- Salesforce (December 11, 2026): 11 selectable events logged as Tasks (7 on by default); status, first/last touch and campaign fields; follow-up Task on Interested; List View import re-syncing every 30 minutes; no new-contact creation yet. Included in Growth; paid add-on on Micro Agency and Agency. [Salesforce announcement](https://www.heyreach.io/blog/salesforce-integration-is-live)
- Public API (API-key auth) groups: campaigns (create, start, pause, resume, update sequence/settings/schedule/accounts, add leads, stop lead), inbox (list, read, send, seen), accounts (connect, status, PIN, reconnect, re-sync), lists, leads/tags, stats, webhooks, My Network, organisation/workspaces/users, email enrichment, blacklist. [API reference](https://documenter.getpostman.com/view/23808049/2sA2xb5F75)
- Webhook events in the API reference: CONNECTION_REQUEST_SENT/ACCEPTED, MESSAGE_SENT, MESSAGE_REPLY_RECEIVED, EVERY_MESSAGE_REPLY_RECEIVED, INMAIL_SENT, INMAIL_REPLY_RECEIVED, FOLLOW_SENT, LIKED_POST, VIEWED_PROFILE, CAMPAIGN_COMPLETED, LEAD_TAG_UPDATED. Optional campaign filter. [API reference](https://documenter.getpostman.com/view/23808049/2sA2xb5F75)
- Further events documented elsewhere: auto-tag Positive/Negative/Generic [Auto-Tag](https://help.heyreach.io/en/articles/14957953-auto-tag-automatic-lead-classification-in-heyreach); AI_DRAFT_AWAITING_REVIEW, and AI/edited/fallback flags on send events [AI Copywriter](https://help.heyreach.io/en/articles/18537335-ai-copywriter-agent)
- MCP server lets AI clients create, configure and launch campaigns. [MCP, June 2026](https://www.heyreach.io/blog/heyreach-mcp-build-and-launch-campaigns-end-to-end)

**Commercial model (affects seat and credit requirements)**
- Growth: per sender, $79/month under 10 senders, $59 at 10+ ($63/$47 on yearly billing); 100 enrichment credits per sender. Micro Agency (25 senders) $999; Agency (50) $1,399; Unlimited $2,999 monthly; Custom and Early Stage options; 14-day trial. [Plans, updated the week of access](https://help.heyreach.io/en/articles/14741630-heyreach-plans-and-pricing-what-s-included-and-how-to-choose)

### Inferences
- A requirements list needs these core entities: Organization, Workspace, User+Role, Sender, LeadList (people/company), Lead, Campaign, SequenceNode, CampaignLead state, Conversation/Message, Tag, Blacklist entry, Webhook, Credit ledger.
- AI, lead database, CRM sync and white-label sit on top of the core loop (sender > list > sequence > schedule > inbox > analytics), which is a sensible first-release scope.

### Gaps
- Help articles for Recruiter import, company imports, list combine/intersect and most integrations were not read in full.
- No dedicated canned-message or tag-management article appeared in the Unibox collection; details come from the Unibox article only.
- The plans article says Unlimited has 300 shared seats (more can be added) and also "Unlimited senders". The wording conflicts. [Plans](https://help.heyreach.io/en/articles/14741630-heyreach-plans-and-pricing-what-s-included-and-how-to-choose)
- Vendor marketing claims "account safety" features; methods were intentionally not researched or recorded.

## Which actions, conditions, delays and states exist?

### Takeaway
A sequence is a branching tree: LinkedIn actions, two LinkedIn conditions (connected, open profile), connection-accepted and email-found branches, third-party hand-offs, per-node delays and END leaves. Campaigns have 8 UI statuses; leads have their own progress states, and a reply stops that lead's sequence.

### Cited Findings

**Actions**
- View Profile; Follow Profile (cannot follow a Connection Request step, which already follows); Like Post; Send Connection Request; Send Message; Send InMail; Find Email. [Sequence actions](https://help.heyreach.io/en/articles/10493916-what-kind-of-action-steps-can-be-used-in-heyreach-sequence)
- Voice note (Beta); Send AI connection note; Send AI message. [Voice V2](https://help.heyreach.io/en/articles/18337831-ai-voice-notes-v2-overview); [AI Copywriter](https://help.heyreach.io/en/articles/18537335-ai-copywriter-agent)
- Multichannel: Add to Instantly, Add to Smartlead, Add to EmailBison. [Sequence actions](https://help.heyreach.io/en/articles/10493916-what-kind-of-action-steps-can-be-used-in-heyreach-sequence)
- Like Post (UI): reactions Like, Celebrate, Support, Funny, Love, Insightful (specific post not selectable); recency window 24h, 3 days, 1 week, 3 weeks, 1 month, 3 months; "skip delay if no eligible post" toggle. [Sequence actions](https://help.heyreach.io/en/articles/10493916-what-kind-of-action-steps-can-be-used-in-heyreach-sequence). The API differs: it adds CURIOUS and a random reaction, and lists windows DAY1, DAY3, WEEK1, WEEK2, MONTH1, MONTH3. [Campaign API](https://www.heyreach.io/blog/campaign-api)
- Connection Request: optional note with variables, fallback and A/B; optional auto-withdraw of unaccepted requests; fails if already 1st-degree, pending, or withdrawn under 3 weeks ago. [Sequence actions](https://help.heyreach.io/en/articles/10493916-what-kind-of-action-steps-can-be-used-in-heyreach-sequence). API: note max 300 chars; withdrawal at least 14 days or never. [Campaign API](https://www.heyreach.io/blog/campaign-api)
- Note allowance: paid LinkedIn accounts unlimited notes of 300 chars; free accounts 200 chars and "5-10" per month [Sequence actions](https://help.heyreach.io/en/articles/10493916-what-kind-of-action-steps-can-be-used-in-heyreach-sequence); another article says "maximum of 10" [Connection limits](https://help.heyreach.io/en/articles/15128619-how-do-connection-request-limits-work-in-heyreach).
- Message: only for existing connections (accepted branch, "connected" branch, or first step for an all-1st-degree list); fallback required. [Sequence actions](https://help.heyreach.io/en/articles/10493916-what-kind-of-action-steps-can-be-used-in-heyreach-sequence). API: max 8,000 chars. [Campaign API](https://www.heyreach.io/blog/campaign-api)
- InMail: subject required (variables allowed, not in fallback subject); Sales Navigator required. [Sequence actions](https://help.heyreach.io/en/articles/10493916-what-kind-of-action-steps-can-be-used-in-heyreach-sequence). API: subject max 200, body max 1,900 chars. [Campaign API](https://www.heyreach.io/blog/campaign-api)

**Conditions and branches**
- "If connected": Connected / Not Connected; pending requests count as not connected. "Open profile check": Open / Not open (needs Sales Navigator). Both may have no delay as the first step. [Sequence actions](https://help.heyreach.io/en/articles/10493916-what-kind-of-action-steps-can-be-used-in-heyreach-sequence)
- Branching actions have a positive branch (e.g. accepted) and a negative one (not completed within the delay). A lead that took the negative branch does not move back. [Launch campaign](https://help.heyreach.io/en/articles/9877952-how-to-launch-your-first-campaign); [Common mistakes](https://help.heyreach.io/en/articles/9932860-campaign-setup-most-common-mistakes-that-cause-underperforming-of-a-campaign-or-account-restriction)
- API node types: CONNECTION_REQUEST, MESSAGE, INMAIL, VIEW_PROFILE, FOLLOW, LIKE_POST, FIND_EMAIL (found / not found), CHECK_IS_CONNECTION, CHECK_IS_OPEN_PROFILE, SEND_LEAD_TO_INSTANTLY, SEND_LEAD_TO_SMARTLEAD, an EmailBison node, END. A reply branch on MESSAGE/INMAIL must be END. [Campaign API, April 21, 2026](https://www.heyreach.io/blog/campaign-api)
- API tree rules: START is implicit; every path ends in END; node fields are nodeType, unconditionalNode, conditionalNode, actionDelay (0-100), actionDelayUnit (HOUR/DAY), payload, optional externalReference (max 100 chars). [Campaign API](https://www.heyreach.io/blog/campaign-api)

**Delays**
- UI: minimum 3 hours between two actions; hours or days. Delay changes are not retroactive for leads already waiting. [Sequence actions](https://help.heyreach.io/en/articles/10493916-what-kind-of-action-steps-can-be-used-in-heyreach-sequence); [Editing](https://help.heyreach.io/en/articles/10493686-can-i-edit-the-sequence-for-a-launched-campaign)
- Vendor advises 7-12 days for the acceptance window. [Common mistakes](https://help.heyreach.io/en/articles/9932860-campaign-setup-most-common-mistakes-that-cause-underperforming-of-a-campaign-or-account-restriction)

**Campaign statuses**
- Draft (fully editable), Scheduled (future start; "Start now"), Starting (checks; up to 15 min), Ongoing, Paused, Finished, Cancelled (permanent; analytics kept), Failed (mostly a disconnected sender). [Status overview](https://help.heyreach.io/en/articles/16520801-campaign-status-overview)
- Finished when: all leads reached the end; remaining leads are connected/failed/excluded; end date reached (midnight UTC); or nothing actionable at launch. [Status overview](https://help.heyreach.io/en/articles/16520801-campaign-status-overview)
- Menu actions: Rename, Edit (auto-pauses), Delete, Cancel, Duplicate, Export sequence. Pause/resume by toggle. [Campaigns screen](https://help.heyreach.io/en/articles/10493768-campaigns-screen-overview); [Pause/resume](https://help.heyreach.io/en/articles/10493626-how-to-pause-and-resume-my-campaign)
- Reviving a Finished campaign needs new leads plus Resume in the UI; the API has resumeFinishedCampaign; integrations and MCP resume automatically. [Status overview](https://help.heyreach.io/en/articles/16520801-campaign-status-overview)
- Failed recovery: reconnect sender, reassign, resume. [Status overview](https://help.heyreach.io/en/articles/16520801-campaign-status-overview)

**Lead states**
- Pending (not enrolled yet), In progress (enrolled), Finished, Paused (manual; not allowed on Pending or Finished leads; resumes at same step), Failed (with reason), Excluded (list or filters). [Lead statuses](https://help.heyreach.io/en/articles/9935919-why-are-my-leads-in-progress-not-enrolled-yet-finished-paused-pending-failed-excluded)
- Step level: Sent, Queued, Failed (Retry / Reassign lead), Paused; queued leads can be paused or removed. [Campaign analytics](https://help.heyreach.io/en/articles/9903249-campaign-analytics-overview)
- "Insufficient credits" pause for AI steps, auto-continuing after top-up. [AI Copywriter](https://help.heyreach.io/en/articles/18537335-ai-copywriter-agent)
- A reply removes the lead from the sequence automatically. [Lead statuses](https://help.heyreach.io/en/articles/9935919-why-are-my-leads-in-progress-not-enrolled-yet-finished-paused-pending-failed-excluded); [Status overview](https://help.heyreach.io/en/articles/16520801-campaign-status-overview)
- Funnel states: Contacted, Accepted, Replied, Interested. [Campaign analytics](https://help.heyreach.io/en/articles/9903249-campaign-analytics-overview)

**Editing a launched campaign**
- Editable: delays, message and note text, A/B variants, InMail subject, Like Post settings, schedule, exclusion list. The lead list cannot be swapped, but leads can be appended. [Editing](https://help.heyreach.io/en/articles/10493686-can-i-edit-the-sequence-for-a-launched-campaign); [Exclusion list](https://help.heyreach.io/en/articles/10493720-how-to-add-an-exclusion-list-to-my-campaign); [Launch campaign](https://help.heyreach.io/en/articles/9877952-how-to-launch-your-first-campaign); [Schedule](https://help.heyreach.io/en/articles/10492660-how-to-configure-a-campaign-s-working-hours-time-zone); [Add to launched campaign](https://help.heyreach.io/en/articles/11657798-how-to-add-leads-to-already-launched-campaigns-in-heyreach)
- Adding/removing steps: help says not possible after launch (duplicate instead) [Editing](https://help.heyreach.io/en/articles/10493686-can-i-edit-the-sequence-for-a-launched-campaign); [Status overview](https://help.heyreach.io/en/articles/16520801-campaign-status-overview). Conflicts: the AI Copywriter article says to pause before adding or changing steps [AI Copywriter](https://help.heyreach.io/en/articles/18537335-ai-copywriter-agent), and API UpdateSequence allows replacing a PAUSED campaign's sequence if compatible with lead states [Campaign API](https://www.heyreach.io/blog/campaign-api).
- Voice note steps can only be added to never-launched campaigns. [Voice V2](https://help.heyreach.io/en/articles/18337831-ai-voice-notes-v2-overview)
- The pause/resume article says Finished campaigns cannot be resumed [Pause/resume](https://help.heyreach.io/en/articles/10493626-how-to-pause-and-resume-my-campaign); the status overview says they can after adding leads [Status overview](https://help.heyreach.io/en/articles/16520801-campaign-status-overview).

### Inferences
- The engine needs a persisted per-lead cursor (node, next-run time, assigned sender, status) and event-driven interrupts (reply, accept, sender disconnect, blacklist, credits).
- UI and API use different status names (API errors refer to ACTIVE/COMPLETED); a new product should define one canonical enum.

### Gaps
- No documented conditions on lead attributes, tags, email opens or reply content; none beyond those listed was found.
- Maximum sequence length/node count and maximum A/B variant count: not found.
- The Campaign API announcement lists no voice or AI node types. Vendor articles say the API/MCP support voice steps; the AI Copywriter article is self-contradictory on whether AI steps can be created via API/MCP. [Voice V2](https://help.heyreach.io/en/articles/18337831-ai-voice-notes-v2-overview); [AI Copywriter](https://help.heyreach.io/en/articles/18537335-ai-copywriter-agent)

## What is the end-to-end user workflow?

### Takeaway
Connect senders, set limits, build a lead list, create a campaign (Leads > Sequence > Senders > Schedule > Preview > Launch), then monitor analytics and handle replies centrally in Unibox, pushing outcomes to a CRM or follow-up campaigns.

### Cited Findings
- 1. Register (14-day trial, no card, limited seats); create workspaces and invite users as needed. [Plans](https://help.heyreach.io/en/articles/14741630-heyreach-plans-and-pricing-what-s-included-and-how-to-choose); [Roles](https://help.heyreach.io/en/articles/11782284-how-to-invite-team-members-and-manage-role-based-permissions-in-heyreach)
- 2. Connect one or more LinkedIn accounts, complete PIN/2FA if asked, wait for sync until "Available", choose inbox privacy. [Connect account](https://help.heyreach.io/en/articles/9877938-how-to-connect-my-linkedin-account-to-heyreach); [Privacy](https://help.heyreach.io/en/articles/10461415-how-to-configure-inbox-privacy-settings-per-linkedin-account)
- 3. Set per-sender daily limits. [Limits](https://help.heyreach.io/en/articles/9892903-how-to-configure-my-sending-limits)
- 4. Build a lead list from any source above; optionally maintain the blacklist. [Leads screen](https://help.heyreach.io/en/articles/10475396-leads-screen-overview); [Blacklist](https://help.heyreach.io/en/articles/16945555-how-to-use-the-blacklist-in-heyreach)
- 5. Campaigns > new campaign > name it. [Launch campaign](https://help.heyreach.io/en/articles/9877952-how-to-launch-your-first-campaign)
- 6. Leads step: pick the list; optional exclusion list; exclusion filters (contacted in other workspace campaigns; messaged by other senders, if visible in Unibox; contacted by the same sender elsewhere; blacklisted people; blacklisted companies). Eligibility is rechecked before each step. [Launch campaign](https://help.heyreach.io/en/articles/9877952-how-to-launch-your-first-campaign). Both blacklist options are ticked by default. [Blacklist](https://help.heyreach.io/en/articles/16945555-how-to-use-the-blacklist-in-heyreach)
- 7. Exclusion-list caveat: lists from non-LinkedIn sources (CSV, API, Clay) need enrichment against LinkedIn before they work as exclusion lists. [Exclusion list](https://help.heyreach.io/en/articles/10493720-how-to-add-an-exclusion-list-to-my-campaign)
- 8. Sequence step: build or import a sequence. [Launch campaign](https://help.heyreach.io/en/articles/9877952-how-to-launch-your-first-campaign)
- 9. Senders step: select one or more; set limits; filter by status or licence; assign voices if needed. InMail campaigns cannot launch unless every sender has Sales Navigator. [Launch campaign](https://help.heyreach.io/en/articles/9877952-how-to-launch-your-first-campaign); [Sender rotation](https://help.heyreach.io/en/articles/9897768-multiple-linkedin-senders-in-one-campaign-sender-rotation)
- 10. Schedule step: start and end date, active hours, time zone, active days. [Schedule](https://help.heyreach.io/en/articles/10492660-how-to-configure-a-campaign-s-working-hours-time-zone)
- 11. Preview and launch; the campaign goes to Scheduled or Starting, then Ongoing. [Launch campaign](https://help.heyreach.io/en/articles/9877952-how-to-launch-your-first-campaign); [Status overview](https://help.heyreach.io/en/articles/16520801-campaign-status-overview)
- 12. Sender rotation spreads leads across the chosen accounts; no limit on sender count in the UI (the API allows 1-100 account IDs). [Sender rotation](https://help.heyreach.io/en/articles/9897768-multiple-linkedin-senders-in-one-campaign-sender-rotation); [Campaign API](https://www.heyreach.io/blog/campaign-api)
- 13. Removing a sender from a paused campaign through the API stops its in-process leads permanently. [Campaign API](https://www.heyreach.io/blog/campaign-api)
- 14. Monitor the Dashboard and step/lead/sender analytics; retry or reassign failed leads. [Campaign analytics](https://help.heyreach.io/en/articles/9903249-campaign-analytics-overview)
- 15. Handle replies in Unibox (that lead's sequence has stopped): reply, also on a colleague's behalf; use canned messages; review auto-tags; tag; add to a list or a re-engagement campaign. [Unibox](https://help.heyreach.io/en/articles/9877943-unibox-screen-overview); [Auto-Tag](https://help.heyreach.io/en/articles/14957953-auto-tag-automatic-lead-classification-in-heyreach)
- 16. Sync out via webhooks, CRM integrations or CSV. [Webhooks](https://help.heyreach.io/en/articles/9877965-webhooks); [HubSpot](https://www.heyreach.io/blog/hubspot-integration-is-live); [Salesforce](https://www.heyreach.io/blog/salesforce-integration-is-live)
- 17. Keep a campaign alive by appending leads; a "needs more leads" notification exists. [Add to launched campaign](https://help.heyreach.io/en/articles/11657798-how-to-add-leads-to-already-launched-campaigns-in-heyreach); [Notifications](https://help.heyreach.io/en/articles/12126425-how-notifications-work-in-heyreach)

### Inferences
- Acceptance criteria worth copying: launch requires leads, a sequence, at least one Available sender and a schedule [Status overview](https://help.heyreach.io/en/articles/16520801-campaign-status-overview); launch warns when a sender is already in another campaign [Common mistakes](https://help.heyreach.io/en/articles/9932860-campaign-setup-most-common-mistakes-that-cause-underperforming-of-a-campaign-or-account-restriction).

### Gaps
- No hands-on test was possible; the workflow is from vendor documentation, not observed UI. The independent review checked (November 2026) states it did not test the product either. [Nerdy Joe](https://nerdyjoe.com/blog/heyreach-review/)
- How leads are assigned among senders (round-robin, capacity-based, stickiness for existing conversations) is not documented in the pages read.

## What user-configurable sending limits and schedules exist?

### Takeaway
Limits are configured per sender, per action type, per day, and shared across all of that sender's campaigns (first-launched gets priority). Schedules are per campaign (dates, hours, days, time zone), with no per-sender hours.

### Cited Findings

**Limits**
- Set from LinkedIn Accounts > Configure limits, or inside a campaign via "Set sender limits": connection requests, messages, follows and other actions. They are maximums; actual volume may be lower. [Limits](https://help.heyreach.io/en/articles/9892903-how-to-configure-my-sending-limits)
- Limit fields, each with a system maximum: connection request, message, InMail, profile view, post like, follow. [API reference](https://documenter.getpostman.com/view/23808049/2sA2xb5F75)
- Connection requests: max 40/day, default 25/day; weekly cap 200 per sender; applies regardless of licence. [Connection limits, updated 4+ months before access](https://help.heyreach.io/en/articles/15128619-how-do-connection-request-limits-work-in-heyreach)
- When LinkedIn refuses more invites because the weekly limit is hit, the sender shows a "Cooldown" indicator and invites stop until the following Monday. [Connection limits](https://help.heyreach.io/en/articles/15128619-how-do-connection-request-limits-work-in-heyreach)
- Warm-up actions (view, follow, like): 40/day per sender. "If connected" and "Open profile" checks: 250/day per sender each. [Sequence actions](https://help.heyreach.io/en/articles/10493916-what-kind-of-action-steps-can-be-used-in-heyreach-sequence)
- InMail credits are LinkedIn's: typically 50/month (varies), open profiles free, refunded on reply. [InMails](https://help.heyreach.io/en/articles/14742230-inmails-in-heyreach-limitations-credits-and-troubleshooting)
- Shared budget: across campaigns (first launched has priority; no user-set campaign priority) and across repeated steps of the same type; upstream step limits throttle downstream ones. [Limits](https://help.heyreach.io/en/articles/9892903-how-to-configure-my-sending-limits); [Common mistakes](https://help.heyreach.io/en/articles/9932860-campaign-setup-most-common-mistakes-that-cause-underperforming-of-a-campaign-or-account-restriction)
- Vendor recommends at most two concurrent campaigns per sender; pausing frees the budget. [Common mistakes](https://help.heyreach.io/en/articles/9932860-campaign-setup-most-common-mistakes-that-cause-underperforming-of-a-campaign-or-account-restriction); [Status overview](https://help.heyreach.io/en/articles/16520801-campaign-status-overview)

**Schedules**
- Per campaign: start date (future allowed, not past, locked after start), end date (auto-finish), time zone, active hours (24h clock, end after start), active weekdays. Editable while running or paused, not when finished. No sender-specific hours or zones. [Schedule](https://help.heyreach.io/en/articles/10492660-how-to-configure-a-campaign-s-working-hours-time-zone)
- API defaults if omitted: Monday-Friday 09:00-17:00 UTC; IANA time zone; at least one day enabled. [Campaign API](https://www.heyreach.io/blog/campaign-api)
- Vendor suggests an 8-12 hour window so daily limits can be reached. [Schedule](https://help.heyreach.io/en/articles/10492660-how-to-configure-a-campaign-s-working-hours-time-zone)

**Other product quotas**
- Blacklist: 1,000 people and 1,000 companies per workspace. [Blacklist](https://help.heyreach.io/en/articles/16945555-how-to-use-the-blacklist-in-heyreach)
- Import caps and Find leads quotas as listed under modules.
- Email enrichment credits are organisation-wide one-time bundles that do not expire. [Email credits, article over a year old](https://help.heyreach.io/en/articles/12855506-how-do-the-email-credits-work-in-heyreach)

### Inferences
- Requirements: a per-sender, per-action daily quota ledger shared by all campaigns, a weekly invite counter, deterministic priority between campaigns, and a UI showing why a step is queued.
- The numbers above are HeyReach product settings, not LinkedIn-published guarantees; LinkedIn's own limits are the hard ceiling.

### Gaps
- Default daily values and maximums for messages, InMail, views, follows and likes were not found (only connection requests: default 25, max 40; warm-up 40).
- No user-configurable weekly or monthly limits were found.
- When the daily counter resets (which time zone) was not found.
- Vendor pages publish warm-up and account-safety guidance; it was deliberately not recorded.

## What changed recently (2025-2026)?

### Takeaway
2026 brought a large expansion: programmatic campaign control (API/MCP), native CRM sync, a redesigned builder and analytics, blacklist, voice notes, AI Copywriter and a built-in lead database. In March 2026 LinkedIn removed the company page and several leadership profiles, per HeyReach itself.

### Cited Findings
- March 25, 2026: a HeyReach CEO post says LinkedIn recently removed the company page and some executives' profiles; the vendor states the product kept running and users were unaffected (vendor claim). [CEO update](https://www.heyreach.io/blog/quick-update-from-nick)
- April 21, 2026: Campaign API (beta): create, sequence, schedule, assign senders and start campaigns. [Campaign API](https://www.heyreach.io/blog/campaign-api)
- April 29, 2026: EmailBison integration, third email partner. [Announcement](https://www.heyreach.io/blog/emailbison-announcement)
- May 18, 2026: native HubSpot integration. [Announcement](https://www.heyreach.io/blog/hubspot-integration-is-live)
- June 12, 2026: 8 new MCP tools for end-to-end campaign build and launch. [MCP](https://www.heyreach.io/blog/heyreach-mcp-build-and-launch-campaigns-end-to-end)
- June 17, 2026: rebuilt Sequence Builder and per-lead message preview. [Announcement](https://www.heyreach.io/blog/new-sequence-builder)
- July 23, 2026: Login API for connecting accounts programmatically. [Announcement](https://www.heyreach.io/blog/linkedin-login-via-api)
- August 26, 2026: Analytics 2.0. [Announcement](https://www.heyreach.io/blog/analytics-2-0)
- September 2, 2026: voice notes, including AI voice from text. [Announcement](https://www.heyreach.io/blog/voice-notes-are-live)
- September 16, 2026: Blacklist. [Announcement](https://www.heyreach.io/blog/blacklist-is-live)
- November 11, 2026: Voice Notes V2 (ElevenLabs, API/MCP, text fallback). [Announcement](https://www.heyreach.io/blog/voice-notes-v2)
- December 7, 2026: AI Copywriter (Beta). [Announcement](https://www.heyreach.io/blog/ai-copywriter)
- December 11, 2026: native Salesforce integration. [Announcement](https://www.heyreach.io/blog/salesforce-integration-is-live)
- December 15, 2026: Find leads database begins batched rollout. [Announcement](https://www.heyreach.io/blog/heyreach-data)
- Also in help docs without a confirmed launch date: Auto-Tag [Auto-Tag](https://help.heyreach.io/en/articles/14957953-auto-tag-automatic-lead-classification-in-heyreach); unified email column [Email column](https://help.heyreach.io/en/articles/14997865-unified-email-column-how-is-a-lead-s-email-address-managed)
- Outdated third-party statements: a November 11, 2026 review says there is no built-in AI writer and no native Salesforce integration; both appeared afterwards. Its author discloses a HeyReach affiliate relationship and no hands-on test. [Nerdy Joe](https://nerdyjoe.com/blog/heyreach-review/)

### Inferences
- The release pace means older reviews and competitor comparisons should not be used as a feature baseline.
- The March 2026 event shows LinkedIn acts against automation vendors; the project should record platform-policy and account-restriction risk as a project-level requirement. LinkedIn's terms were not researched in this task.

### Gaps
- No official changelog page was found (heyreach.io/changelog, /product-updates and /updates returned 404); the timeline comes from blog posts and may be incomplete.
- 2025 releases were not systematically traced; launch dates for role permissions, Master View, the original MCP server and integrations from that period were not verified.
- Third-party reports of a mid-2026 price increase were not verified against a primary source; only current prices are recorded.
