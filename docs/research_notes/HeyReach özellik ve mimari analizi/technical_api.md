# HeyReach technical surface: public API, webhooks, integrations, data model

Research date: 2026-12-21. Unless dated otherwise, facts reflect the live documentation on that date. Out of scope and not recorded: anything about avoiding LinkedIn's detection, account login/session mechanics, network settings, safe-volume numbers, and LinkedIn private APIs.

Notes for the writer:
- The primary source is HeyReach's OpenAPI 3.1 file (https://docs.heyreach.io/openapi.json) and its docs site. The docs index is https://docs.heyreach.io/llms.txt, and each endpoint has its own `.md` page listed there.
- The spec looks generated from examples. Some response fields are typed `string` in one endpoint and `integer` in another, and many are marked required. Treat field names as reliable and types/optionality as indicative (inference).

## 1. What endpoints and resources does the public API expose? Authentication and rate limits?

### Takeaway
HeyReach has a broad, RPC-style REST API (125 operations in the spec, 14 of them organization-level) covering campaigns, sequences, lists, leads, senders, inbox, stats, webhooks, blacklist, lead search, AI drafts and voice notes. It uses a static `X-API-KEY` header, limited to 300 requests/minute and 15 requests per 2 seconds.

### Cited Findings

**Auth, limits, errors**
- Base URL is `https://api.heyreach.io/api/public/`; every request sends `X-API-KEY`; keys never expire but can be deleted or deactivated; `GET /auth/CheckApiKey` tests a key. — [API overview](https://docs.heyreach.io/hey-reach-api.md)
- Rate limit is max 300 requests per minute and 15 requests in any 2 seconds, shared by all requests. Excess returns `429` with a plain-text error and no `Retry-After` header; docs advise waiting 2 seconds, or up to a minute. — [API overview](https://docs.heyreach.io/hey-reach-api.md)
- A separate Organization API key (admins only, "highest access privileges") manages workspaces, users and keys, with its own 300 requests/minute limit. — [Organization overview](https://docs.heyreach.io/hey-reach-api/organization.md)
- Lead search has an extra limit of 30 searches per 60 seconds per account, and that one does return `Retry-After` (`FIND_LEADS_SEARCH_RATE_LIMITED`). — [OpenAPI](https://docs.heyreach.io/openapi.json)
- Error bodies are `{errorMessage, errorCode}` on newer endpoints; malformed requests return a validation body listing `errors`; 401/429 are plain messages; 403 `NO_ACTIVE_SUBSCRIPTION` and feature-gate codes exist. — [Message tasks overview](https://docs.heyreach.io/hey-reach-api/message-tasks.md), [OpenAPI](https://docs.heyreach.io/openapi.json)
- Some campaign writes can return 404 `CAMPAIGN_API_NOT_ENABLED` ("the campaign API is not enabled for your account"). — [OpenAPI](https://docs.heyreach.io/openapi.json)

**Resource map** (paths relative to `/api/public`) — all from [OpenAPI](https://docs.heyreach.io/openapi.json) / [docs index](https://docs.heyreach.io/llms.txt)

| Resource | Operations |
|---|---|
| Campaigns (`/campaign`) | `GetAll`, `GetById`, `Create`, `CreateV2`, `CreateCampaignFromTemplate`, `StartCampaign`, `Pause`, `Resume`, `UpdateSettings`, `UpdateSchedule`, `UpdateAccounts`, `AddLinkedInAccountsToCampaign`, `RemoveLinkedInAccountsFromCampaign`, `UpdateSequence` (+V2), `GetCampaignSequence` (+V2), `AddLeadsToCampaign` (+V2), `StopLeadInCampaign`, `GetLeadsFromCampaign`, `GetCampaignsForLead`, `PATCH UpdateLeadCustomFields/...`. No campaign delete endpoint is listed |
| Lists (`/list`) | `GetAll`, `GetById`, `CreateEmptyList` (`USER_LIST` or `COMPANY_LIST`), `AddLeadsToList` (+V2), `GetLeadsFromList`, `GetCompaniesFromList`, `GetListsForLead`, `DeleteLeadsFromList`, `DeleteLeadsFromListByProfileUrl`, `PATCH UpdateLeadCustomFields/...` |
| Leads and tags | `/lead/GetLead`, `GetTags`, `AddTags`, `ReplaceTags`; `/lead_tags/CreateTags` |
| Lead search (`/find_leads`) | `GetFilterOptions`, `SearchLeads`, `SaveLeads`, `GetImport`, `StopImport`, `GetLimits` |
| Sender accounts (`/li_account`) | `GetAll`, `GetById`, `GetAccountStatus/{id}`, `RemoveAccount/{id}`, `Resync`, `UpdateInboxConfiguration`, plus connection/re-authentication/network-setting operations (not examined, see Gaps) |
| Inbox (`/inbox`) | `GetConversationsV2` (offset), `GetConversationsV3` (cursor), `GetChatroom/{accountId}/{conversationId}`, `GetVoiceMessageAudio/...`, `SendMessage`, `SetSeenStatus` |
| Stats (`/stats`) | `GetOverallStats`, `GetOverallStatsByCampaign` |
| Webhooks (`/webhooks`) | `CreateWebhook`, `GetWebhookById`, `GetAllWebhooks`, `UpdateWebhook` (PATCH), `DeleteWebhook` |
| AI review queue (`/message_tasks`) | `List`, `Counts`, `Get/{id}`, `Approve/{id}`, `UseFallback/{id}`, `BulkApprove`, `BulkUseFallback` |
| AI context (`/ai_context`) | CRUD + `GetUsage` |
| Voice (`/voice`) | predefined/custom/ElevenLabs voices, static clips, sender voice assignment |
| Enrichment (`/enrichment`) | `POST enrich-email` returns `jobId`; `GET enrich-email/check-job/{jobId}` |
| Blacklist (`/blacklist`) | Get/Add/Remove for leads and for companies |
| Network (`/MyNetwork`) | `GetMyNetworkForSender`, `IsConnection` |
| Organization (`/management/organizations`) | users and role invites (admins, members, managers), workspaces CRUD (seat limits), sender accounts across workspaces incl. `MoveToWorkspace`, per-workspace API keys |

**Key request/response shapes** — [OpenAPI](https://docs.heyreach.io/openapi.json)
- `AddLeadsToCampaignV2`: up to 100 leads; body `{campaignId, accountLeadPairs:[{linkedInAccountId, lead:{firstName,lastName,location,summary,companyName,position,about,emailAddress,profileUrl,customUserFields:[{name,value}]}}], resumeFinishedCampaign, resumePausedCampaign}`; returns `{addedLeadsCount, updatedLeadsCount, failedLeadsCount}`. Custom field names are limited to alphanumerics and `_`.
- `StopLeadInCampaign`: `{campaignId, leadMemberId, leadUrl}`.
- `campaign/GetAll`: request `{offset, limit (max 100), keyword, statuses[], accountIds[]}`.
- `CreateV2`: `{name (1-50 chars), linkedInUserListId, linkedInAccountIds (1-100), excludeContactedFromOtherCampaigns, excludeHasOtherAccConversations, excludeContactedFromSenderInOtherCampaign, excludeListId, excludeFromLeadBlacklist (default true), excludeFromCompanyBlacklist (default true), schedule, sequence, ai*}`; returns `{campaignId}`. Default schedule is Mon-Fri 09:00-17:00 UTC.
- Schedule object: `dailyStartTime`, `dailyEndTime` (`HH:mm:ss`), IANA `timeZoneId`, seven `enabled<Day>` booleans, `startDate`, `endDate`.
- Stats: request `{accountIds[], campaignIds[], startDate, endDate}`; response has `byDayStats` and `overallStats` with `profileViews, postLikes, follows, messagesSent, totalMessageStarted, totalMessageReplies, inmailMessagesSent, totalInmailStarted, totalInmailReplies, connectionsSent, connectionsAccepted, messageReplyRate, inMailReplyRate, connectionAcceptanceRate`, plus `aiStats`.
- `SendMessage`: `{linkedInAccountId, conversationId, message, subject}`. It addresses an existing conversation.
- `GetConversationsV3`: cursor paging (`limit` 1-100, `cursor`, `from`, `to`), filters by sender ids, campaign ids, search string, lead id or profile URL, tags, auto tags, seen; returns `{items, totalCount, nextCursor, hasNextPage}`. It was introduced to remove V2's deep-paging limit.
- `find_leads/SaveLeads` is asynchronous (returns `importId`, `listId`, `creditsCharged`) and explicitly not idempotent.

**Older third-party audit (2026-05-04)**
- A community CLI author reported then that `StartCampaign` was undocumented (Postman listed only `Resume`), that `Resume` rejects DRAFT campaigns, and that resuming a campaign with an empty lead list returned success and reverted to PAUSED. `StartCampaign` is documented today. — [bcharleson/heyreach-cli audit](https://github.com/bcharleson/heyreach-cli/blob/main/HEYREACH_API_AUDIT.md)

### Inferences
- (Inference) Verb-in-path naming with many reads over POST, plus V1/V2/V3 duplicates, suggests an internal app API that was exposed publicly and versioned per endpoint. A new design could use resource-oriented routes, one pagination style (cursor), idempotency keys and `Retry-After`.
- (Inference) No idempotency-key mechanism is documented; only `voice/CreateCustomVoice` uses a `clientRequestId` for safe retries.
- (Inference) Cursor paging on the inbox indicates conversations are the highest-volume collection.

### Gaps
- The older Postman collection ([link](https://documenter.getpostman.com/view/23808049/2sA2xb5F75)) did not render in the fetch tool. It was not compared with docs.heyreach.io.
- Connection, re-authentication and network-setting operations under `/li_account` exist but were deliberately not examined, because of the research constraints.
- No API changelog or deprecation policy was found.
- Which plans include API access was not researched.

## 2. Which webhook events exist and what do payloads contain?

### Takeaway
The public API lists 14 event types, one per webhook, optionally filtered by campaign. Payloads are JSON with a common envelope (`event_type`, `timestamp`, `correlation_id`) plus `lead`, `sender`, `campaign` and `recent_messages` blocks; official full schemas were found for only two newer events.

### Cited Findings
- Event types: `CONNECTION_REQUEST_SENT`, `CONNECTION_REQUEST_ACCEPTED`, `MESSAGE_SENT`, `MESSAGE_REPLY_RECEIVED` (first reply only), `INMAIL_SENT`, `INMAIL_REPLY_RECEIVED` (first reply only), `EVERY_MESSAGE_REPLY_RECEIVED` (messages and InMails), `FOLLOW_SENT`, `LIKED_POST`, `VIEWED_PROFILE`, `CAMPAIGN_COMPLETED`, `LEAD_TAG_UPDATED`, `VOICE_NOTE_RECEIVED`, `AI_DRAFT_AWAITING_REVIEW`. — [Create Webhook](https://docs.heyreach.io/hey-reach-api/webhooks/create-webhook)
- Create body: `{webhookName, webhookUrl, eventType, campaignIds[]}`; an empty `campaignIds` means all campaigns. `UpdateWebhook` also takes `isActive`. — [OpenAPI](https://docs.heyreach.io/openapi.json)
- A stored webhook is `{id, webhookName, webhookUrl, eventType, campaignIds[], isActive, customHeaders:[{name,value}]}`. — [OpenAPI](https://docs.heyreach.io/openapi.json)
- `VOICE_NOTE_RECEIVED` (official schema): `event_type="voice_note_received"`, `timestamp`, `correlation_id` (uuid), `conversation_id`, `is_inmail`, `recent_messages[{creation_time, message, is_reply, message_type, voice_note{transcript, transcript_status: DONE|NO_SPEECH|FAILED}}]`, `sender{id, first_name, last_name, full_name, email_address, profile_url}`, `lead{id, profile_url, first_name, last_name, full_name, location, summary, company_url, company_name, position, about, email_address, enriched_email, custom_email, tags[], lists[{name,id,custom_fields}]}`, `campaign{name,id,status:int}` (only if tied to a campaign), `external_reference` (null here). `campaignIds` does not filter this event. — [Create Webhook](https://docs.heyreach.io/hey-reach-api/webhooks/create-webhook.md)
- `AI_DRAFT_AWAITING_REVIEW` (official schema): `event_type, timestamp, correlation_id, task_id, draft_id, campaign_id, step_node_id, linkedin_account_id, lead_id, review_deadline_utc`. No draft text or lead details. Delivery is best effort, retries can arrive after the task was decided, the list endpoint is the source of truth, and Make/n8n do not offer it. — [Create Webhook](https://docs.heyreach.io/hey-reach-api/webhooks/create-webhook.md)
- `MESSAGE_SENT`, `MESSAGE_REPLY_RECEIVED` and `EVERY_MESSAGE_REPLY_RECEIVED` messages can carry `message_type` (`Voice|Gif|Attachment|Post`, omitted for text) and `voice_note` (status can be `PENDING`); InMail payloads do not. — [Create Webhook](https://docs.heyreach.io/hey-reach-api/webhooks/create-webhook.md)
- Third-party sample of `message_sent` (June 2026): `{event_type, correlation_id, timestamp, sender{profile_url, full_name, email_address}, lead{profile_url, full_name, email_address, company_name, position}, campaign{id,name}, recent_messages[{message, creation_time, is_reply}]}`. It may be abbreviated. — [Outreach Magic docs](https://outreachmagic.io/docs/heyreach-integration)
- A sequence step's `externalReference` (max 100 chars) is documented as "returned via API and webhooks". — [OpenAPI](https://docs.heyreach.io/openapi.json)
- Third-party (page updated 2026-12-03): failed deliveries are retried up to five times over 24 hours; no user-facing delivery logs; one event type per webhook; webhook names max 25 characters; duplicate webhooks deliver each event twice. — [OutboundSync guide](https://outboundsync.com/docs/integrations/engagement/heyreach/webhooks/heyreach-webhook-guide/)
- The same guide lists auto-tag events (Generic, Positive, Negative are named) and `auto_tag` payload data. These are not in the public API's `eventType` list. It also says messages outside campaigns only trigger the every-reply and tag-updated events, and only if all-conversation tracking is enabled. — [OutboundSync guide](https://outboundsync.com/docs/integrations/engagement/heyreach/webhooks/heyreach-webhook-guide/)
- UI setup is under Integrations > Webhooks (name, URL, campaigns, event type, on/off toggle). — [Help center](https://help.heyreach.io/en/articles/9877965-webhooks)

### Inferences
- (Inference) `correlation_id` is the natural consumer-side dedupe key, but docs only call it "an id for this event" and do not promise it is stable across retries.
- (Inference) The thin-event pattern of the AI review webhook (ids only, poll for truth) and the fat payload of the others are both options; a new design should version its payload schemas, which HeyReach does not appear to do publicly.
- (Inference) No webhook signature is documented (no "signature"/"HMAC" in the spec); custom headers look like the only way to authenticate deliveries. A new design should sign payloads.

### Gaps
- Official field-by-field payloads for connection, InMail, follow/like/view, tag and campaign-completed events were not obtained. HeyReach's [Notion webhook page](https://heyreach.notion.site/HeyReach-Webhooks-Documentation-400c53b3aa8743d085937419bccfe276) did not render.
- Retry policy, ordering guarantees and timeouts were not found in official sources.
- The `UpdateWebhook`/`CreateWebhook` docs do not show how custom headers are set.

## 3. What integrations exist?

### Takeaway
HeyReach offers Zapier, Make, n8n, a hosted MCP server, an official CLI, Clay, HubSpot, and sequence-step handoffs to three cold-email tools. Integrations mostly mirror the same capability set: webhook-type triggers plus campaign, list, inbox and stats actions.

### Cited Findings

**MCP and AI agents** — [MCP connector doc](https://docs.heyreach.io/mcp/mcp-connector.md)
- Hosted server at `https://mcp.heyreach.io/mcp`. Claude, Claude Code, ChatGPT and Codex connect by sign-in with a workspace consent page; Cursor, VS Code, n8n, Make, Clay and others use an MCP key in `X-MCP-KEY` (one workspace per key). Access depends on plan and workspace permissions.
- The tool table has 54 tools (campaigns, sequences, leads, tags, lists, lead search, inbox, sending messages, stats, blacklist, voice, webhooks). Each is labelled read/change/overwrite/delete so clients can ask for confirmation; every tool except `list_workspaces` takes `workspaceId`.
- The docs site also has its own docs MCP server (`https://docs.heyreach.io/_mcp/server`), separate from the product connector. — [llms.txt](https://docs.heyreach.io/llms.txt)

**CLI**
- HeyReach publishes a CLI (Homebrew, Scoop, shell installer) that uses the API key and ships an "AI skill" for coding assistants. — [HeyReach-CLI-releases](https://github.com/HeyReach/HeyReach-CLI-releases)

**Automation platforms**
- Zapier: 11 triggers (campaign completed, connection request accepted/sent, follow sent, InMail sent/reply, liked post, message sent/reply, tag updated, viewed profile), 8 write actions (add lead to campaign, add lead to list, create empty list, delete lead from list, pause, resume, send message, stop lead) and 14 read queries. — [Zapier app page](https://zapier.com/apps/heyreach/integrations)
- Make: app labelled "Verified" and maintained by HeyReach, with 11 triggers, 15 actions, 8 searches. — [Make](https://www.make.com/en/integrations/heyreach)
- n8n: per-workspace n8n API key; web version uses a "HeyReach API" node (trigger via webhook creation; campaign, inbox, list, stats, webhook actions); desktop version installs community package `n8n-nodes-heyreach`. — [Help center](https://help.heyreach.io/en/articles/12504692-how-to-integrate-heyreach-with-n8n)
- npm `n8n-nodes-heyreach`: latest 1.0.5, published 2025-10-04; repository listed as `r-Howitzer/n8n-nodes-heyreach`. — [npm registry](https://registry.npmjs.org/n8n-nodes-heyreach)
- The Organization API issues separate key types per workspace: `publicApi`, `n8N`, `make`, `zapier`, `mcp`. — [OpenAPI](https://docs.heyreach.io/openapi.json)

**CRM, data and outreach tools**
- HubSpot (native, OAuth; article dated 2026-05-19): contact updates on lead added to campaign and reply received; timeline activities for connection sent/accepted/withdrawn, messages, InMails, replies, campaign and list changes, handoff to Instantly/Smartlead; writes a HeyReach property group (first touch, campaign, reply counts, intent Positive/Neutral/Negative). Needs a lead email, is not retroactive, one connection per workspace. The article is inconsistent about whether "connection accepted" is also a contact-update trigger. — [Help center](https://help.heyreach.io/en/articles/14891660-how-to-integrate-heyreach-with-hubspot)
- A search summary says the HubSpot card is labelled "Beta" in help content. — [Help center HubSpot collection](https://help.heyreach.io/en/collections/19662471-hubspot)
- Clay: a "HeyReach > Add Lead to Campaign" enrichment authenticated with the API key, with custom variables (from a search summary). — [Help center](https://help.heyreach.io/en/articles/9910966-how-to-integrate-heyreach-with-clay)
- Instantly, Smartlead and EmailBison are sequence node types (`SEND_LEAD_TO_*`); when a lead replies in HeyReach the external lead is paused, removed or stopped. — [OpenAPI](https://docs.heyreach.io/openapi.json)
- ElevenLabs can be connected for voice notes; the API/MCP can never read or set the key. — [MCP connector doc](https://docs.heyreach.io/mcp/mcp-connector.md)
- The marketing page also names Slack and PostHog as sync targets. — [API and webhooks page](https://www.heyreach.io/api-webhooks)

### Inferences
- (Inference) A shared core (API + outbound events) with thin adapters is enough to reach Zapier, Make, n8n, CLI and MCP; build the API and event layer first.
- (Inference) Separate keys per integration allow independent revocation and attribution of traffic.
- (Inference) Salesforce and Pipedrive appear to be reached through automation platforms rather than native connectors.

### Gaps
- The full native-integration catalogue page was not retrieved.
- Make action and search module names were not visible.
- Third-party community MCP servers and CLIs exist on GitHub; they were not evaluated and should not be confused with official ones.

## 4. What can be inferred about the data model and lead/campaign state machine?

### Takeaway
The model is Organization > Workspace, holding senders, lists, leads, campaigns (with a binary-tree sequence), conversations and webhooks. A lead's progress in a campaign is tracked on three independent axes (campaign status, connection status, message status), which is the most useful design pattern to copy.

### Cited Findings

**Entities and fields** — [OpenAPI](https://docs.heyreach.io/openapi.json)
- Workspace: `workspaceId, workspaceName, seatsLimit, usedSeats`. Blacklists are workspace-scoped ([Blacklist overview](https://docs.heyreach.io/hey-reach-api/blacklist.md)).
- Sender account: `id, emailAddress, firstName, lastName, profileUrl, isActive, activeCampaigns, authIsValid, isValidNavigator, isValidRecruiter`, per-action cooldown fields, and `accountLimits` (current and max limits per action type: follow, message, InMail, profile view, post like, connection request).
- Lead: `linkedin_id` (member id), `profileUrl, firstName, lastName, headline, imageUrl, location, companyName, companyUrl, position, about, summary, industry, connections, followers, experiences, education, emailAddress, enrichedEmailAddress`, tags, custom fields (stored per list; max 100 per request, name max 128, value max 2048 chars).
- List: `id, name, totalItemsCount, listType (USER_LIST|COMPANY_LIST), creationTime, campaignIds`; create also returns `isDeleted, status, search`.
- Campaign: `id, name, creationTime, linkedInUserListId, campaignAccountIds[], status, progressStats{totalUsers, InProgress, Pending, Finished, Failed, ManuallyStopped, Excluded}`, exclusion flags, `excludeListId`, `organizationUnitId`, AI settings (`aiContextLibraryEntryId, aiGoal, aiTone, aiRules, aiNoteExample, aiMessageExample, aiReviewOn, aiReviewDeadlineDays, aiAutoSendFallback`).
- Campaign lead (from `GetLeadsFromCampaign`): `id, linkedInUserProfileId, linkedInUserProfile, creationTime, lastActionTime, failedTime, leadCampaignStatus, leadConnectionStatus, leadMessageStatus, errorCode, leadCampaignStatusMessage, linkedInSenderId`.
- Conversation: `id, linkedInAccountId, campaignId?, read, groupChat, blockedByMe, blockedByParticipant, lastMessageAt, lastMessageText, lastMessageType, lastMessageSender, totalMessages, correspondentProfile (with tags and autoTags), messages[{createdAt, body, subject, postLink, isInMail, sender, aiMessageType: AI|AI_EDITED|FALLBACK}]`.
- Auto tag: `name, campaignId, campaignName, linkedInAccountId, creationTime`.
- AI review task: `id, draftId, kind, status, campaignId, linkedInAccountId, leadId, stepType, createdAt, dueAt, reviewFlags, draftText, fallbackText`.
- Blacklist lead entry has `matchingStatus` (`Matching, Matched, NotFound, BroadMatch`, ...) and `resolutionStage`.

**Sequence model** — [OpenAPI](https://docs.heyreach.io/openapi.json)
- Node: `{nodeType, actionDelay (0-100), actionDelayUnit (HOUR|DAY), payload, conditionalNode, unconditionalNode, externalReference}`. The start node is implicit and every path ends in `END`.
- Node types: `CONNECTION_REQUEST, MESSAGE, INMAIL, VIEW_PROFILE, FOLLOW, LIKE_POST, END, CHECK_IS_CONNECTION, CHECK_IS_OPEN_PROFILE, FIND_EMAIL, SEND_LEAD_TO_INSTANTLY, SEND_LEAD_TO_SMARTLEAD, SEND_LEAD_TO_BISON, AI_CONNECTION_REQUEST, AI_MESSAGE`.
- `conditionalNode` is the true branch for connection requests and checks; on message/InMail/AI message nodes it is the exit taken when the lead replies and must be `END`.
- Most post-action delays must be between 3 hours and 500 days.
- `MESSAGE` payload (V2): `messageVersions[]` (TEXT or VOICE; one picked at random per lead) plus `fallbackMessage` used when a variable has no value or voice cannot be produced.
- At most 5 AI steps (at most 1 AI connection request); steps after an AI step must also be AI.
- Once leads have entered a campaign, the sequence shape cannot change, only payloads and delays (V2). The V1 doc says paused campaigns remap leads to compatible positions.

**Campaign states**
- Listed statuses: `DRAFT, IN_PROGRESS, PAUSED, FINISHED, CANCELED, FAILED, STARTING` ([GetCampaignsForLead](https://docs.heyreach.io/hey-reach-api/campaigns/get-campaigns-for-lead.md)); `SCHEDULED` also appears in edit rules ([OpenAPI](https://docs.heyreach.io/openapi.json)).
- `Create` yields DRAFT; `StartCampaign` activates and requires a valid sequence and at least one connected sender. — [OpenAPI](https://docs.heyreach.io/openapi.json)
- Edits (settings, schedule, senders, sequence) are allowed only in DRAFT, SCHEDULED, PAUSED; editing a SCHEDULED campaign reverts it to DRAFT. The lead list and start date cannot change after first start. Removing a sender from a paused campaign stops its assigned leads permanently. — [OpenAPI](https://docs.heyreach.io/openapi.json)

**Lead states**
- Per-campaign status: `Pending, InSequence, Finished, Paused, Failed`; the cross-campaign view adds `Excluded` and `PendingOrExcludedToBeCalculated`. Connection status: `None, ConnectionSent, ConnectionAccepted`. Message status: `None, MessageSent, MessageReply`. — [OpenAPI](https://docs.heyreach.io/openapi.json)
- Help center (updated 2026-09-16): Pending = not yet enrolled; In Progress = entering or in sequence; Finished = reached the end or replied (a reply ends the sequence automatically); Paused = manual, resume returns to the last step, Pending/Finished cannot be paused; Failed = e.g. disconnected sender; Excluded = matched an exclusion filter or list. — [Help center](https://help.heyreach.io/en/articles/9935919-why-are-my-leads-in-progress-not-enrolled-yet-finished-paused-pending-failed-excluded)
- A connection-request step fails the lead if already 1st-degree or already pending; a message step fails a lead who is not a connection. A pending request can be withdrawn after a configured number of days. — [Help center](https://help.heyreach.io/en/articles/10493916-what-kind-of-action-steps-can-be-used-in-heyreach-sequence)

**Other state machines** — [OpenAPI](https://docs.heyreach.io/openapi.json)
- AI review task: `Open -> Done | Expired | Obsolete`; a decision is final; on expiry the fallback is sent; `Obsolete` when the lead is stopped/removed/moved on ([Message tasks](https://docs.heyreach.io/hey-reach-api/message-tasks.md)).
- Lead import job: `PENDING -> IN_PROGRESS -> SUCCEEDED | FAILED | STOPPED`.
- Voice transcript: `PENDING -> DONE | NO_SPEECH | FAILED`.

### Inferences
All items below are inferences, not documented HeyReach internals.
- Core entities for a similar system: Organization, Workspace, User/Role, ApiKey, SenderAccount, Lead (global identity keyed by member id/profile URL), List, ListMembership (holds custom fields), Campaign, SequenceNode, CampaignSender, CampaignLead (enrolment with sender assignment and current node), ActionLog, Conversation, Message, Tag, BlacklistEntry, Webhook, WebhookDelivery, MessageTask.
- Probable campaign transitions: `DRAFT -> (SCHEDULED) -> STARTING -> IN_PROGRESS <-> PAUSED -> FINISHED`, with `FAILED`/`CANCELED` as error or abort terminals. FINISHED can be reactivated (the add-leads flag `resumeFinishedCampaign` implies it).
- Probable lead transitions: `Pending -> InSequence -> Finished | Failed`; `InSequence <-> Paused`; `Pending -> Excluded` at evaluation time (lazy, hence `PendingOrExcludedToBeCalculated`); `any active -> stopped` via StopLeadInCampaign (counted as `totalUsersManuallyStopped`).
- A scheduler evaluates due enrolments periodically: docs say an approved AI draft is sent "on the lead's next campaign pass", and pending leads are inserted "later for execution". Execution needs per-sender queues, quotas, a schedule window and timezone.
- Sender selection per lead is persisted (accountLeadPairs, `linkedInSenderId`), giving conversation continuity.
- Soft deletion is likely (`isDeleted` on lists, `isCampaignDeleted` in stats).

### Gaps
- The internal status of a lead stopped through the API (which status string it shows) is not stated.
- Exact triggers for campaign `FAILED`, `CANCELED`, `STARTING` are not documented.
- Numeric sending limits and pacing were deliberately not recorded.
- Retry behaviour for failed steps is not documented.

## 5. Is there public information about the engineering stack or architecture?

### Takeaway
No engineering blog or architecture write-up was found. The API's conventions point to a .NET backend, and an unverified job-ad snippet says .NET Core, PostgreSQL and Angular.

### Cited Findings
- The careers page showed no specific engineering role or technology requirements on 2026-12-21, only an open "write your own job description" card. — [Careers](https://www.heyreach.io/careers)
- The footer of the API/webhooks page links to Careers and a general product blog, with no engineering blog. — [API and webhooks page](https://www.heyreach.io/api-webhooks)
- The public spec uses names such as `PublicSequenceNodeDtoV2` and `CampaignScheduleApiDto`, a `TimeSpan` type with `HH:mm:ss` format, and error text like `invalid delay: 00:00:00`. — [OpenAPI](https://docs.heyreach.io/openapi.json)

### Inferences
- (Inference) `TimeSpan`, the DTO suffixes and the validation "problem details" bodies are typical of ASP.NET Core (C#).
- (Inference) Voice transcription and synthesis, lead search and email enrichment behave as asynchronous jobs (job ids, pending states, 503 "engine busy"), suggesting background workers. No queue or database technology is documented by these behaviours.

### Gaps
- Unverified, do not state as fact: search-engine summaries from separate queries report a HeyReach job ad, "Senior Full Stack Engineer (.NET Core, PostgreSQL, Angular)", in Skopje, North Macedonia, apparently several months old or more. A direct fetch of the indexed page did not contain it, and the URL is omitted because it includes an individual's name. A human should check HeyReach's LinkedIn jobs listing.
- Hosting/cloud provider, message queue, data stores and service architecture: nothing reliable found.
- Account execution infrastructure was out of scope and not researched.
