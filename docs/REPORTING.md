# How to report a finding

Several of these projects get hundreds of new pull requests a month. A finding only helps if it is new, real and easy to check.

1. **Search first.** Look through open and closed issues for the behaviour, not only for your wording. If it is known, add your script as a comment only if it adds something.
2. **Check the main branch.** The scorecard tests the latest release. It may already be fixed.
3. **Check the documentation.** If the behaviour is documented, it is a discussion about a default, not a bug.
4. **If it is a security problem, use the project's private channel.** Look for `SECURITY.md` before you open a public issue.
5. **Run it and write it yourself.** Run the script on your own machine and read the framework code it points at. Say in two or three sentences what you expected, what happened, and who gets hurt. Then paste the output of `torncall repro`. Never post anything that still says it is waiting for your review.
6. **Wait for a yes before you write code.** Many projects close pull requests that have no approved or assigned issue.
7. **Say if you used AI.** Several projects require it, and some use a label for it.
8. **Send one report at a time,** and answer questions about it quickly.

Rules change. Read `CONTRIBUTING.md` in the project before every first report. For example, Google ADK shows accepted pull requests as closed, with a `merged` label, because they land through an internal copy of the repository.
