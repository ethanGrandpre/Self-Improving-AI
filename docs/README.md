# Limited browser edition

This separate, static GitHub Pages edition leaves the Python desktop application intact.

It executes three actual sorting/deduplication implementations in a Web Worker. Each comparison uses the same fresh randomized corpus for both versions, alternating order across five paired timings. The page independently checks every returned result. Acceptance requires correct results and a timing reduction beyond a conservative noise threshold. It records rejected and failed attempts too. A 12-second timeout and emergency stop terminate the worker.

History and activity persist in localStorage in this browser profile, with up to 200 experiments and 300 events. Export JSON for a backup. Source viewing and restoration of previously accepted implementations are included. No data is uploaded by the browser app. History is not synchronized between devices. Network access is needed to load the website, but no external dependencies are loaded.

There is no language model, Python execution, generated objective, arbitrary source editing, or autonomous software improvement in this edition. Continuous mode repeats real measurements of the selected candidate until paused or the tab closes. Model intelligence and memory consumption are not measured. Algorithms are fixed and visible, and timings can vary with browser scheduling and machine load. The website does not alter device security settings or grant permission to run unapproved applications.

GitHub Pages publishes the root of `main`; the root `index.html` opens this `docs/` application. The Python application, installation scripts, source snapshots and distribution files remain outside this directory.
