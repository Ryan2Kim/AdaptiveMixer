# Website AI usage

This task is scoped to web/ at the user's request; the project-root log and documentation were not changed.

| date | file | what AI did | what I changed |
| --- | --- | --- | --- |
| 2026-12-04 | web/index.html | Added semantic radio, library template, read-only statuses, sliders, actions, and local-only assets. | Pending your review. |
| 2026-12-04 | web/style.css | Added minimal responsive layout and class/data-state presentation for empty, preparing, playing, disabled, error, and drag states. | Pending your review. |
| 2026-12-04 | web/app.js | Added MQTT, one-song upload/load/eject, cancellation race handling, statuses, gain throttling, ordered labels, model requests, validation, and broker-free demo. | Pending your review. |
| 2026-12-04 | web/app.test.cjs | Added 22 dependency-free behavior tests; also checked desktop/mobile rendering and demo interactions in local headless Chrome. | Pending your review. |
| 2026-12-04 | web/README.md | Documented setup, files, state transitions, MQTT connections, native control updates, constraints, and verification. | Pending your review. |
| 2026-12-04 | web/AI_USAGE.md | Recorded all six AI-assisted website files within the authorized folder. | Pending your review. |

vendor/mqtt.min.js was supplied by the user and was not edited. Temporary local browser profiles and screenshots were removed after verification.

| date | file | what AI did | what I changed |
| --- | --- | --- | --- |
| 2026-12-04 | web/app.js | Added native ready-library dragging, private song-ID transfer, direct guarded load on radio drop, drag/over class cleanup, and unchanged file-drop/click paths. | Pending your review. |
| 2026-12-04 | web/app.test.cjs | Added eight drag/drop regressions; all 30 website tests pass. Confirmed native drag behavior separately in local headless Chrome demo. | Pending your review. |
| 2026-12-04 | web/README.md | Documented prepared-song dragging, the one-slot guards, CSS hooks, and updated verification results. | Pending your review. |
| 2026-12-04 | web/AI_USAGE.md | Recorded the four web-only files assisted during library drag/drop work. | Pending your review. |
| 2026-12-04 | web/app.js | Fixed live eject lock by separating prepared-song selection from stop acknowledgment, bounding upload waiting to five seconds, preserving reconnect intent until superseded, accepting legacy idle status, and restoring UTF-8 status punctuation. | Pending your review. |
| 2026-12-04 | web/app.test.cjs | Added eight regression cases; reproduced the second-cycle lock before the fix and passed all 38 website tests after it, including five repeated live-mode cycles with missing idle acknowledgments. | Pending your review. |
| 2026-12-04 | web/README.md | Updated eject/selection/upload semantics, reconnect behavior, refresh instructions, and verification results. | Pending your review. |
| 2026-12-04 | web/AI_USAGE.md | Recorded the four web-only files assisted during the live eject-lock fix. | Pending your review. |
