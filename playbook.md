# SEM / SEO operating standard · reviewed 2026-12-19

Use this source-backed playbook as guidance, not a guarantee of results.
- Conversion goals first: primary actions must reflect real business value; secondary actions are observations, with exceptions for custom goals. Audit conversion actions and actual lead quality before optimizing bids. Google: https://support.google.com/google-ads/answer/11461796
- Smart Bidding: consider conversion volume, lag, realistic targets, budget and the learning cycle; assess after 1–2 conversion cycles, not a single day. No universal conversion threshold. Google: https://support.google.com/google-ads/answer/13020501
- Search: group by intent and relevant landing, use tightly relevant exact/phrase for low-budget, uncertain-tracking accounts; broader match only after evidence and verified conversion signals. Don't add broad negative indiscriminately: a relevant query with zero conversions can be noise or delayed attribution. Check positive/negative conflicts and service relevance.
- RSA: distinct, accurate headlines and descriptions, coherent independently, context-matched page, useful assets. Google recommends two good/excellent RSAs per group where appropriate; ad strength is guidance, not business profitability. https://support.google.com/google-ads/answer/6167122
- Budget: never confuse average daily budget with instantaneous spend cap. Evaluate marginal CPA, volume, lost impression share, and actual qualified leads; changes are hypotheses, not promises. https://support.google.com/google-ads/answer/10486637
- v26 bidding: Search supports standalone TARGET_CPA; distinguish from MAXIMIZE_CONVERSIONS. The engine allows one-shot delegated activation or bidding only with verified measurement and conservative prerequisites. Increases always need separate human consent. Never remove resources. https://developers.google.com/ads/blog/posts/2026/06/updates-to-smart-bidding-strategy
- Health/privacy: never use patient lists, sensitive remarketing, inferred medical conditions for audience targeting, private details, or promises of cure. Do not send raw search terms, patient information or form content to the LLM. https://support.google.com/adspolicy/answer/16701855
- SEO/CRO: inspect live status, canonical, indexability, meaningful unique title and H1, internal links, helpful content and mobile usability; separate information intent from booking intent, align ad/landing/CTA; verify contact paths. Technical signals are not ranking guarantees. https://developers.google.com/search/docs/fundamentals/seo-starter-guide
- Keyword Planner: estimates, not actual traffic/CPA; geo and language matter; handle Explorer restrictions explicitly. https://developers.google.com/google-ads/api/docs/keyword-planning/generate-keyword-ideas
- Change controls: explain evidence, expected mechanism, risk, alternatives, evaluation window; preserve old ads; validateOnly first, apply only explicitly approved or specifically pre-delegated activation/bidding and verify. https://developers.google.com/google-ads/api/docs/campaigns/create-campaigns

## Measurement and API maintenance · reviewed 2026-12-21

- Google Ads REST uses the major path /v26; minor updates are incorporated without changing that path. Explorer can restrict Keyword Planner; identify access errors, do not infer missing data means zero. Google Cloud console is the authority for access level.
- GA4 key event registrations are configuration evidence only. Cross-check observed aggregate events, Ads primary actions, event delivery after consent and actual successful contact. Never claim a registration certifies a lead.
  https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1beta/properties.keyEvents/list
  https://developers.google.com/analytics/devguides/reporting/data/v1/quotas
- GTM published-version inventory differs from workspaces and runtime behavior; no tag publication via this sprint. Do not fetch or expose custom HTML/variable values to the model.
  https://developers.google.com/tag-platform/tag-manager/api/reference/rest/v2/accounts.containers.versions/live
  https://developers.google.com/tag-platform/tag-manager/api/v2/limits-quotas
- GSC URL inspection describes the indexed version, not a live browser test. The browser only probes explicitly authorized public pages. Separate SEO evidence from paid conversion verification.
- Do not upload contact information or offline conversion data associated with sensitive health categories to advertising platforms. No customer match, custom sensitive segments, or personalized targeting of minors. No promise of improved conversion rates without observed measurement.
- Treat official documentation as a maintained source of evidence, not permission to change operator limits. Review the links and API release notes before changing integrations.
