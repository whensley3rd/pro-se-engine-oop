The DocketWorker foundation exists but current GUI handlers still call run and
print_dockets synchronously, freezing Tk during portal and PDF work.

Wire the existing DocketWorker into the composition root and Docket UI. Do not
create another job system or share UI-owned SQLite/Playwright objects with it.
Poll events on Tk; render progress/results and human CAPTCHA prompts on Tk.
Preserve captured session/case/search context, partial filing counts, cancellation
and safe shutdown. Coordinate all operations using the same portal tab, including
scheduled searches. Preserve the current layout, State placeholder and all
uncommitted work. Do not restart/interfere with the running application/browser.

Coordinate this work with original case-file downloads and the existing complete
document-workflow verification issue #9. The new download action must represent
docket plus filing downloads accurately.

Implemented in the working tree: production/mock containers inject the existing
BackgroundDocketWorker; main.py passes it to the Docket screen. The screen submits
immediately and polls events through Tk after. Worker-owned SQLite/Playwright,
main-thread CAPTCHA/progress/results, cancellation, captured job context and
nonblocking logout/shutdown are integrated. Competing schedule operations and
active search deletion are blocked. State and Docket layout remain intact.
The action is labelled Download dockets + case files; separate filing/docket
summaries are retained for success, incomplete discovery and cancellation.

Automated Tk heartbeat, CAPTCHA thread, summaries, scheduling exclusion and
logout checks pass. Latest full suite: 742 passed, 1 intermittent Tk startup skip;
that case passed in isolation. Final focused UI/download tests: 59 passed, 1
startup skip, also passed alone. Boundary validation and diff check pass.

Remain open for user/live acceptance. The currently running application and
browser were not restarted or altered, and Computer Use blocked live portal
inspection because it could not confidently identify Chrome's URL. New code
will load on the user's next application launch.
