# User direction, 8 Oct 2026 ~03:30 IST (unrefined notes, to be reviewed — NOT yet decided)

Status: **REVIEW PENDING.** To be reviewed after the 8 Oct morning deployment, outside market hours. Every point is
checked by the relevant specialist agent and against market/industry standards before anything is built; the lead
may decline or propose changes (user: "don't blindly implement user requirements").

The user's notes, verbatim in substance:

1. "Don't open WSL from vasun's account" — why is vasun still connected at all?
2. Why does the website access 127.0.0.1?
3. Keep the app local on this laptop for now; git updated with the latest code; **version** the application and
   document the steps to run each version, so we can go back and investigate.
4. This is still a development project: the market-hours change freeze blocks pushes. Since the system is local and
   all data is on disk, allow pushing changes while the market is live; live fixes go through hotfix pipelines.
5. Remove the enable/disable and other scripts and keep everything simple: build the app, deploy it in a Docker
   container locally, and access the web URL as admin.
6. Mobile: can we have an APK to install on phones?
7. Extensive code cleanup: keep only code relevant to us; move the rest to a separate folder (kept for reference,
   deleted later if not needed). Cleanup includes any leaked secrets or credentials.
8. Clean up the development board: remove all DONE tickets; track progress from here (new UI design, refactoring,
   new development machine).
9. A proper document on how to run and debug the application, always kept current, and added to the release gate.
10. How capable is the product: how much can a user/admin trust its output — no manipulated values.
11. Never forget the intent: make the user aware of what each scenario means and how it helps/affects them, how the
    current market move should be understood; explain OI data in layman terms; **levels** of explanation (newbie vs
    experienced, jargon only at the higher level).
12. Since we develop on the same machine, can we skip deployment and run the application in the live market on
    localhost? (needs the lead's input)
13. All changes per market standards and specialised-agent review (mandatory) — make this the default way of working
    without the user repeating it.
14. Deploy only once there is good progress locally.
15. While refactoring, keep removed code in a separate folder to revisit later.

Review plan (proposed): one specialist pass each — ops/release (3, 4, 5, 9, 12, 14), mobile (6), security (7 secrets),
codebase cleanup (7, 15), PMO/board (8), trust and evidence (10), trader-education UX (11), process (13) — then a
written recommendation per point for the user's decision.
