# Admin AI Intelligence

The existing admin navigation links `/admin/intelligence`. It uses the existing distinct admin cookie/proxy,
backend `current_admin` authorization, design tokens, responsive layouts, loading/error states and real APIs.
No website-user token grants administration. The optional runtime starts disabled and the page says so
without querying missing optional tables.

Sections: Overview, Continuous Learning, Fashion Sources, Fashion Trends, Model Registry, Quality Analytics,
Failure Analysis and Settings. Quality/failure panels use sampled measured event data and retain unknown states.
The separate existing Settings page retains the master learning switch and reported-feedback insights.
The new page supports persistent independent flags, source registration/enable/disable, authorized dataset
imports, queued source/trend actions, actual crawl histories and compatible shadow checkpoint rollback.
Concurrent setting edits use expected revisions; changes and admin actions are audited.

Available flags: event collection, feedback enrollment, online shadow updates, shadow inference, local
embedding extraction, crawler, trend analysis, eligible unreferenced studio styling, structured fashion
retrieval, colour personalization and scheduled shadow preference training. Human approval is required.
Extended quality/repair and automatic deployment controls remain visibly unavailable and cannot be
enabled through the API. Enabling embeddings without reviewed local files yields unavailable, not fake vectors.

Customer Settings adds owner-only colour preference opt-in, explicit colour selection and deletion/reset.
Feedback adds optional 1–5 ratings and a single preferred image per shoot when the backend advertises support.
Neutral stars remain unlabelled. Ratings are owned/version-bound; contradictory negative/preferred choices
and stale images are rejected. Existing written feedback remains visible without requiring a negative rating.

The requested dedicated outfit, dataset, quality/failure review panels and complete training/deployment
administration are not all present. Frontend unit tests and TypeScript have been executed; a browser-level
mobile/accessibility visual review remains outstanding. Do not interpret an implemented switch or a clean
type check as proof of production ML quality or a fully validated dashboard.
