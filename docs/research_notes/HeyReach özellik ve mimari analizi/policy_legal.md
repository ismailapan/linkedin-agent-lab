# Policy and legal position of LinkedIn automation tools such as HeyReach (state as of 21 December 2026)

## What do LinkedIn's User Agreement and help pages say about automation, bots, scraping and third-party tools?

### Takeaway
LinkedIn prohibits unauthorized automation, scraping, extensions, page overlays and AI agents that act on its website; this covers automated connection requests and messaging, which is the core function of a HeyReach-style tool. The only permitted third-party routes are approved software, official APIs, approved partner workflows and "authorized agentic tools".

### Cited Findings
- The User Agreement in force is "Effective on November 3, 2025". — [LinkedIn User Agreement](https://www.linkedin.com/legal/user-agreement)
- Section 8.2 says users may not "Develop, support or use software, devices, scripts, robots or any other means or processes (such as crawlers, browser plugins and add-ons or any other technology) to scrape or copy the Services, including profiles and other data from the Services". Note "Develop, support" covers the builder, not only the end user. — [LinkedIn User Agreement](https://www.linkedin.com/legal/user-agreement)
- 8.2 also bans: "Use bots or other unauthorized automated methods to access the Services, add or download contacts, send or redirect messages, create, comment on, like, share, or re-share posts, or otherwise drive inauthentic engagement". — [LinkedIn User Agreement](https://www.linkedin.com/legal/user-agreement)
- 8.2 also bans: using another's account ("such as sharing log-in credentials or copying cookies"); "Override any security feature or bypass or circumvent any access controls or use limits"; "Overlay or otherwise modify the Services or their appearance"; "Copy, use, display or distribute any information (including content) obtained from the Services, whether directly or through third parties (such as search tools or data aggregators or brokers), without the consent of the content owner"; and monetizing "the Services or related data or access to the same, without LinkedIn's consent". — [LinkedIn User Agreement](https://www.linkedin.com/legal/user-agreement)
- LinkedIn reserves the right to limit use of the Services, including number of connections and ability to contact members, and to restrict, suspend or terminate accounts for breach or misuse. — [LinkedIn User Agreement, s. 3.4](https://www.linkedin.com/legal/user-agreement)
- Help page "Prohibited software and extensions" (shown as "Last updated: 2 weeks ago" when fetched 21 Dec 2026, i.e. early December 2026): "we don't permit the use of unauthorized third party software, including 'crawlers', bots, browser plug-ins/extensions, or AI agents that copy data, modify the appearance of, or automate activity on LinkedIn's website." Fake accounts and fake engagement are also banned. — [LinkedIn Help a1341387](https://www.linkedin.com/help/linkedin/answer/a1341387)
- Same page: "Using approved third-party software, including official APIs and authorized agentic tools, is permitted as long as the usage adheres to LinkedIn's terms and policies." The example given is LinkedIn Hiring Pro for Claude, which connects through LinkedIn's OAuth client. — [LinkedIn Help a1341387](https://www.linkedin.com/help/linkedin/answer/a1341387)
- Warning sign named by LinkedIn: a tool that asks you to "directly share your LinkedIn login credentials or pass session tokens outside of standard authorization processes". — [LinkedIn Help a1341387](https://www.linkedin.com/help/linkedin/answer/a1341387)
- Listed features of prohibited tools: automatically copying member posts, profile or contact information; "Performing actions on LinkedIn automatically or via your interaction with the tool"; and asking users to share data obtained with the tool (data co-ops). — [LinkedIn Help a1341387](https://www.linkedin.com/help/linkedin/answer/a1341387)
- Consequences: "degraded user experience, restricted functionality, or account restriction, especially in cases where we observe harmful behavior." — [LinkedIn Help a1341387](https://www.linkedin.com/help/linkedin/answer/a1341387)
- A second help page says a restricted user is asked to review and disable the automating software. — [LinkedIn Help a1340567](https://www.linkedin.com/help/linkedin/answer/a1340567)

### Inferences
- A tool that logs into customer accounts and sends invitations/messages on a schedule falls squarely under the bot/automated-methods clause, whether it is a browser extension or cloud-hosted. No "safe volume" or "human-like" version is carved out in the texts reviewed.
- The exposure has two layers: each customer risks account restriction, and the vendor risks contract-based claims (see hiQ, Proxycurl below) plus removal of its own LinkedIn presence.

### Gaps
- LinkedIn publishes no definition or public application route for "authorized agentic tools" in the pages reviewed; a blog-derived claim that the page was rewritten in December 2026 to add AI agents could not be checked against the earlier version.
- Official numeric invitation/message limits were not found on the help pages reviewed.

## Has LinkedIn taken any action against HeyReach itself (2025-2026)? What happened and what did HeyReach say?

### Takeaway
Confirmed by HeyReach's own statements: in late March 2026 LinkedIn removed HeyReach's company page and restricted or removed several HeyReach officers' personal profiles, without notice. I found no lawsuit against HeyReach and no LinkedIn statement about it; the reason is not publicly established.

### Cited Findings
Company's own account (primary source for HeyReach, not independently verified):
- "LinkedIn removed the HeyReach company page and restricted the personal profiles of our CEO, CTO, CRO, and CMO." Date given: 25 March 2026; "No notice, no communication." HeyReach says it lost the ability to post, run ads and keep a company presence. — [HeyReach blog](https://www.heyreach.io/blog/heyreach-ban)
- HeyReach says "Customer accounts, campaigns, and the platform itself continued operating normally", and frames it as a takedown of a vendor's marketing presence in line with a wider enforcement pattern against third-party tools. — [HeyReach blog](https://www.heyreach.io/blog/heyreach-ban)
- A CEO update says the company page and "a few of our personal profiles (CTO, CRO, CMO)" were removed, the restrictions are "temporary", there is "zero impact" on the product, and "We'll be back on LinkedIn eventually". — [HeyReach CEO update](https://www.heyreach.io/blog/quick-update-from-nick)
- A founder post on X dated 26 March 2026 (date derived from the post ID) says the removal was "2 days ago" and that the company page and founders' profiles were deleted; it also claims $18K MRR added in those two days. — [X post](https://x.com/nikolak47/status/2037093757737459722)
- A founder post dated 21 October 2026 (ID-derived) still refers to the March removal of the company page and both co-founders' profiles; a 29 September 2026 article is titled "We bootstrapped a LinkedIn tool to $18M ARR (even after LinkedIn banned us)". Seen only as search-result text (X returned HTTP 402 to direct fetch). — [X post](https://x.com/nikolak47/status/2112981368959549639), [X article](https://x.com/nikolak47/article/2104971428420628908)

HeyReach's contract position:
- HeyReach's Terms make the customer "responsible for complying with any relevant terms and conditions of the Third-Party Platform", say the provider "cannot ensure" integrations will be maintained, disclaim responsibility for "any adverse action taken against the Customer by a third-party platform" (in an EEA-specific paragraph), require customer indemnity, and make the customer the data controller for outreach involving enriched data. — [HeyReach Terms of Service](https://www.heyreach.io/terms-of-service)

Discrepancies and third-party claims:
- Date: 24 March (implied by founder post) vs 25 March (company blog). Scope: the blog lists CEO, CTO, CRO, CMO; the CEO update's parenthesis lists only CTO, CRO, CMO; other posts say founders' profiles. Wording varies between "restricted", "removed", "deleted", "banned". — sources above
- Vendor/competitor blogs covering the event say LinkedIn never published a reason. These blogs have commercial interests. — [Wonda](https://www.wonda.sh/blog/linkedin-automation-safety-heyreach-ban), [Overloop](https://overloop.com/blog/heyreach-review) (from search summaries)
- A widely repeated claim that about 40% of automation-tool accounts were restricted in Q1 2026 is described by a critical source as an estimate, not a statistic. Treat as unreliable. — [LeadsForLinked](https://www.leadsforlinked.com/blog/linkedin-automation-limits-and-safety.html) (from search summary)

### Inferences
- Status "confirmed": page and officer-profile removal (admitted by the company itself). Status "company claim only": customer accounts unaffected, temporary nature, revenue growth. Status "unconfirmed/speculative": LinkedIn's motive and any technical explanation.
- "Temporary" should not be relied on: as of 21 October 2026, about seven months later, the founder was still describing the removal and no source reported a return.

### Gaps
- Follower counts for the removed page circulate in search summaries (about 16,400) but could not be tied to a verified source.
- No official LinkedIn statement or spokesperson comment found; no reputable general news coverage of the HeyReach removal found (only the company, its founder and vendor blogs).
- Current (December 2026) status of the HeyReach page was not checked directly on LinkedIn; no report of reinstatement was found.
- No court filing involving HeyReach was found (search-based; dockets were not searched exhaustively).

## Other recent enforcement and court cases against automation/scraping vendors

### Takeaway
LinkedIn litigates against scrapers and fake-account operators and wins settlements with permanent injunctions and data deletion (hiQ 2022, Proxycurl 2025, ProAPIs 2026); against sales-tool vendors it has also used page removals (Apollo.io and Seamless.AI, March 2025). Scraping public data may not violate the US computer-fraud statute, but contract claims remain.

### Cited Findings
- hiQ: the Ninth Circuit (April 2022) affirmed a preliminary injunction for hiQ, finding serious questions whether scraping public profiles violates the CFAA; on 4 November 2022 the district court found hiQ breached the User Agreement (hiQ's equitable defenses remained open); a consent judgment filed 6 December 2022 entered $500,000 against hiQ, permanently enjoined scraping and fake accounts, and required deletion of code and member data. Stipulated conclusions have no precedential value. — [Proskauer](https://www.proskauer.com/blog/hiq-and-linkedin-reach-proposed-settlement-in-landmark-scraping-case); [stipulation](https://s3.documentcloud.org/documents/23429042/hiq-stip.pdf)
- Proxycurl: sued January 2025; resolved July 2025. Proxycurl must permanently delete improperly obtained LinkedIn data, stop unlawful access, and send the permanent injunction to its customers. It had already shut down earlier in July, citing the lawsuit. — [LinkedIn News, 28 July 2025](https://news.linkedin.com/2025/LinkedInWinsLegalBattleToProtectMemberData); [Social Media Today](https://www.socialmediatoday.com/news/linkedin-wins-legal-case-data-scrapers-proxycurl/756101/)
- ProAPIs/Netswift: sued October 2025 (N.D. Cal. 5:25-cv-08393) over scraping via fake accounts; consent judgment September 2026 (signed about 16 September) requires them to stop scraping, stop selling/transferring the data, stop using fake accounts and delete scraped data. The defendant publicly disputed that it "offer[s] tools to scrape LinkedIn" while agreeing to the judgment. No merits ruling. — [The Record, 21 Sep 2026](https://therecord.media/linkedin-wins-court-order-blocking-mass-scraping); [docket document](https://storage.courtlistener.com/recap/gov.uscourts.cand.457309/gov.uscourts.cand.457309.36.0.pdf) (listed in search, not opened)
- Apollo.io and Seamless.AI: company pages disappeared from LinkedIn in early March 2025 (reported as 6 March); both offered Chrome extensions used to take data from LinkedIn. Apollo stated on 10 March 2025 it was working with LinkedIn to understand the "brand page restriction" and that services were not disrupted. LinkedIn gave no public reason. — [MarTech](https://martech.org/a-pair-of-lead-gen-providers-have-disappeared-from-linkedin/)
- A competitor blog reports Apollo's page was later restored; Seamless.AI's status is unclear. — [Salesmotion](https://salesmotion.io/blog/linkedin-removed-apollo-brand-page-2025-alternatives)
- Related regulator action (data protection, not LinkedIn): the French CNIL fined KASPR EUR 240,000 on 5 December 2024 for collecting contact details from LinkedIn, including from users who had limited their visibility, plus retention, transparency and access-request failures. In March 2026 CNIL closed the compliance order after KASPR chose to delete its database and stop collecting from LinkedIn. — [CNIL fine](https://www.cnil.fr/en/data-scraping-kaspr-fined-eu240000); [CNIL closure](https://www.cnil.fr/en/closure-order-issued-against-kaspr)

### Inferences
- The "hiQ won, so scraping is legal" reading is wrong for a builder: the end result was a contract breach finding, a $500,000 judgment and a permanent injunction.
- A tool that operates logged-in accounts is in a weaker position than hiQ's public-data scraping, since the users and the vendor are bound by the User Agreement.

### Gaps
- No 2026 LinkedIn lawsuit against a pure outreach-automation vendor (of HeyReach's type) was found. This is search-based, not a docket audit.
- Turkish court or regulator actions concerning LinkedIn automation tools: none found.
- Page removals reported for other vendors (Evaboot, Lemlist, La Growth Machine) are only mentioned by HeyReach/blogs and were not verified.

## What can be built legitimately: official APIs, partner programs, Sales Navigator, human-in-the-loop designs?

### Takeaway
A self-serve developer can get only sign-in, basic profile/email and posting/commenting/liking on the authenticated member's behalf; invitations and messaging APIs are restricted to approved partners, and the Sales Navigator API is closed to new partners. The realistic compliant product is an outreach workspace/CRM plus drafting assistant in which the user performs every LinkedIn action manually, with non-LinkedIn channels (e.g. email, under data protection law) for anything automated.

### Cited Findings
- Open (self-serve) permissions: profile and email (Sign in with LinkedIn) and w_member_social ("Post, comment and like posts on behalf of an authenticated member"). Most other permissions and partner programs need explicit approval. — [Microsoft Learn: Getting access](https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access) (updated June 2026)
- Messages API: "restricted to approved partners". Messages only to first-degree connections; each must be tied to a specific member action, not "an automated or scheduled event"; the member opts in, can edit the draft and must take an affirmative action to send; no incentives. — [Messages API](https://learn.microsoft.com/en-us/linkedin/shared/integrations/communications/messages) (page dated December 2023)
- Invitations API: "Usage of this API is restricted to approved partners, subject to limitations via API agreement." — [Invitations API](https://learn.microsoft.com/en-us/linkedin/shared/integrations/communications/invitations) (page dated April 2022)
- Sales Navigator Application Platform: "We are not currently accepting new partners for access to the LinkedIn Sales Navigator API." For existing partners, Display Services can embed profile views and connect/message/InMail functions; there are also analytics export and CRM sync services. — [SNAP docs](https://learn.microsoft.com/en-us/linkedin/sales/) (page dated May 2025); [Getting access](https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access)
- API Terms of Use (last revised 13 December 2022) prohibit using Content or APIs "to automate posting"; using Content for bulk messages, promotions or offers; selling or making Content available to third parties; advertising/ad targeting use; and scraping or crawling LinkedIn content outside the APIs. Storage/caching is generally prohibited unless expressly permitted, with deletion on user request, account closure or termination. — [LinkedIn API Terms of Use](https://www.linkedin.com/legal/l/api-terms-of-use)
- Compliance API permissions are closed to new requests. — [Getting access](https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access)

### Inferences
- "Post on behalf of member" being an open permission does not permit scheduled auto-posting: API Terms 3.1 prohibits automating posting with the APIs or Content; a user-initiated publish is the safe reading. Check the exact clause before building a scheduler (LinkedIn's approved marketing partners operate under separate program terms).
- A compliant human-in-the-loop design: the app holds campaign plans, task lists, reminders, message drafts (AI-assisted), status tracking entered by the user, and reporting. The user opens LinkedIn normally and sends each request/message personally.
- What such a design must avoid: browser extensions that read or inject into LinkedIn pages, "one click in the tool sends on LinkedIn" features ("via your interaction with the tool" is listed as prohibited), storing LinkedIn credentials or session cookies, and automatic copying of profile data.
- Even manually copied LinkedIn information is not clearly free to reuse: 8.2 bars copying/using information obtained from the Services without the content owner's consent. Lead data is better sourced from the user's own CRM, forms, events or licensed providers with a lawful basis.
- Official LinkedIn products (Sales Navigator, InMail, LinkedIn advertising) are the sanctioned paid route to reach people who are not connections.

### Gaps
- No public application path or criteria for Messages/Invitations API partnership was found; availability to a new small developer should be assumed nil unless LinkedIn says otherwise.
- Sales Navigator CSV/CRM export permissions and InMail allowances were not researched.
- Whether users may import LinkedIn's own member data download into a third-party CRM, and the EEA Member Data Portability API, were not researched.

## Data protection obligations under KVKK (Turkey) and GDPR for storing lead data and sending outreach

### Takeaway
Publicly visible LinkedIn data is still personal data: under KVKK, "made public" does not license marketing use; under GDPR, legitimate interest is possible but conditional, with mandatory notice and an absolute right to object to direct marketing. Turkey additionally has commercial electronic message rules (Law 6563 / İYS).

### Cited Findings
KVKK (Law 6698):
- Art. 5: processing needs explicit consent unless a listed condition applies, including data made public by the data subject (5/2-d) and legitimate interests that do not violate fundamental rights (5/2-f). Art. 10: controller must inform the data subject at collection (identity, purpose, recipients, method and legal basis, rights). Art. 11: rights of access, correction, erasure, objection to adverse automated analysis, compensation. Art. 12: security duties; joint responsibility with processors. Art. 13: answer requests within 30 days, free of charge. — [KVKK, English text of the law](https://www.kvkk.gov.tr/Icerik/6649/Personal-Data-Protection-Law) (English page may predate the 2024 amendments)
- KVKK announcement of 16 December 2020: being publicly accessible is not enough to be "made public"; the person's intention and purpose matter. Using names, phone numbers or emails obtained from social media accounts to send advertising SMS/email is processing outside the publication purpose and is not covered by Art. 5/2-d. — [KVKK "Alenileştirme" announcement](https://www.kvkk.gov.tr/Icerik/6843/-ALENILESTIRME-HAKKINDA-KAMUOYU-DUYURUSU)
- Decision 2021/1243 (9 December 2021): an HR firm sent a promotional email to a person without any Art. 5 condition; fine TRY 50,000 and an order to destroy the data and report the logs. — [KVKK decision summary](https://www.kvkk.gov.tr/Icerik/7274/2021-1243)
- Decision 2022/861: a marketing company that used a work email found via search engines for commercial messages was fined TRY 150,000 (secondary source). — [law firm summary](https://ergur.av.tr/ilgili-kisinin-internet-arama-motorlarinda-yapilan-aramalardan-elde-edilen-is-yeri-e-postasinin-acik-rizasi-alinmaksizin-veri-sorumlusu-bir-pazarlama-sirketi-tarafindan-ticari-elektronik-il-2022861-80/)
- Cross-border transfers (relevant for non-Turkish hosting or AI APIs): Art. 9 was amended by Law 7499 (published 12 March 2024, in force 1 June 2024) to adequacy decisions, appropriate safeguards (e.g. standard contracts, binding rules) and limited occasional exceptions; signed standard contracts must be notified to the Authority within five business days. — [KVKK Standard Contracts](https://kvkk.gov.tr/Icerik/7991/Standard-Contracts); [Mondaq](https://www.mondaq.com/turkey/data-protection/1586136/matters-to-be-considered-in-standard-contracts-to-be-used-in-the-transfer-of-personal-data-abroad); [CottGroup](https://www.cottgroup.com/tr/blog/item/standard-contract-notification-obligation-and-penalties) (secondary)

Turkey, commercial electronic messages (Law 6563 and regulation):
- Messages to merchants and craftsmen (tacir/esnaf) do not require prior consent, but their addresses must be registered in İYS (Message Management System), refusals checked and honoured; a recipient who refuses cannot be messaged without new consent; refusals received by the sender are reported to İYS within three business days. — [Law 6563](https://www.mevzuat.gov.tr/MevzuatMetin/1.5.6563.htm); [regulation summary](https://alomaliye.com/2020/01/04/ticari-iletisim-ve-ticari-elektronik-iletiler/); [Ministry of Trade İYS](https://ticaret.gov.tr/ic-ticaret/ticari-elektronik-iletiler/ileti-yonetim-sistemi-iys) (wording taken from search summary)

GDPR (EU Regulation 2016/679):
- Territorial scope reaches non-EU controllers offering goods/services to, or monitoring behaviour of, people in the EU. — [Art. 3(2)](https://gdpr-info.eu/art-3-gdpr/)
- Lawful bases include consent and legitimate interests not overridden by the person's rights (Art. 6(1)(f)). — [Art. 6](https://gdpr-info.eu/art-6-gdpr/)
- Recital 47: legitimate interest requires careful assessment including reasonable expectations; direct marketing "may be regarded as" a legitimate interest. — [Recital 47](https://gdpr-info.eu/recitals/no-47/)
- When data is not collected from the person: notice within a reasonable period, at most one month, and at the latest at first communication (Art. 14(3)). — [Art. 14](https://gdpr-info.eu/art-14-gdpr/)
- Right to object to direct marketing at any time; after objection, processing for that purpose must stop; the right must be brought to attention clearly and separately at latest at first communication (Art. 21(2)-(4)). — [Art. 21](https://gdpr-info.eu/art-21-gdpr/)
- Maximum fines for breaches of basic principles/legal basis and data subject rights: EUR 20 million or 4% of worldwide annual turnover, whichever is higher (Art. 83(5)). — [Art. 83](https://gdpr-info.eu/art-83-gdpr/)
- ePrivacy Directive Art. 13 separately governs unsolicited electronic marketing: consent-based for natural persons (with a soft opt-in for existing customers); protection of legal persons is left to member states. — [Directive 2002/58/EC Art. 13, UK copy of the EU text as of 2020](https://www.legislation.gov.uk/eudr/2002/58/article/13/data.html)

### Inferences
- A SaaS lead tool is typically a processor for its customers' campaign data (customer = controller, as HeyReach's terms assert), but becomes a controller if it builds or enriches its own lead database. The contract label does not decide this on its own.
- Minimum product features: per-record source and legal basis, notice text/link in the first message, objection/suppression list applied across campaigns, deletion and access-request handling, retention limits, a DPA with customers, sub-processor list, transfer safeguards, and security controls. For Turkish recipients, İYS check before commercial email/SMS and, as a default for non-merchant individuals, prior consent.
- For cold outreach to Turkish individuals using data scraped or copied from LinkedIn, the KVKK position above makes reliance on "publicly available" very weak.

### Gaps
- No KVKK decision specifically about LinkedIn data or LinkedIn direct messages was found.
- Whether LinkedIn in-platform messages count as "commercial electronic messages" under Law 6563, or "electronic mail" under ePrivacy Art. 13 in a given member state, was not resolved.
- VERBİS registration thresholds/exemptions, and member-state B2B email rules, were not researched.
- EUR-Lex and mevzuat.gov.tr did not load directly; GDPR text was taken from gdpr-info.eu (unofficial consolidation). This is research, not legal advice; a Turkish data protection lawyer should confirm before launch.
