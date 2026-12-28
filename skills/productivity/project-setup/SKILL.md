---
name: project-setup
description: Set up a new claude.ai project for a development, so its repo and its instructions follow the user's home repo. Use when the user asks to set up a project, or to bring a new repo into their agent team.
---

# Project setup

The **home repo** holds the rules that every project of the user's follows. Its **onboarding page** says what a new project needs: the text for the project's instructions, the cloud environment, and the steps by which a repo joins. This skill is the order of work; the page is the source for everything else. Read it fresh on every run, and where the two differ, the page wins.

- Home repo: `matheus-sancha/MS-Home`, unless the user names another.
- Onboarding page: `docs/onboarding.md` in it.

The user has already created the claude.ai project, since no tool can. The skill's place is that project's own chat, where the tools for project settings are (`get_project_settings`, `update_project_settings`). In a session without them, do the rest, and give the user the finished instructions in one code block to paste into the project's settings.

## 1. Read the onboarding page

Add the home repo to the project with the settings tool, or to this session with `add_repo`. Then read the page, and every file it points to for a step you will take, through the GitHub connector or `gh`, whichever the session is allowed.

- The home repo can't be reached: ask the user to connect GitHub or to add the repo in the project's settings, and stop until it is there.
- The page names a cloud environment: compare it with the project's own (`get_project_settings` gives its id, `get_environment` its name). When they differ, ask the user to change it in the project's settings before any thread starts, because a running thread keeps the environment it started in.

_Done when_: you have read the page in this session, and the environment matches or the user knows which one to pick.

## 2. Settle four answers

Take what the user already said, and ask for the rest, one question per message:

1. **Name** of the development. Propose the repo name that follows from it.
2. **Goal**, in one or two sentences.
3. **Finish line**: what is true when it is done. A library that is never finished has none, and the page says what that changes.
4. **Repo**: one that exists, a new private one, or a new public one. Recommend private: it can go public later, while what was public once may have been copied.

Then show the four answers with what will be created, and get one yes for all of it.

_Done when_: the user said yes to the four answers together.

## 3. Get the repo

- **It exists:** use it as it is.
- **It is new:** create it private, with a first commit, because a pull request needs a branch to go into. Use the GitHub connector's `create_repository` with `private` and `autoInit` on, or `gh api user/repos -f name=<name> -F private=true -F auto_init=true`. When both are refused, give the user the link `https://github.com/new?name=<name>&visibility=private`, ask them to tick **Add a README**, and wait.
- **It should be public:** the user makes that switch, under **Settings → General → Danger Zone** of the repo. Give the link, and go on meanwhile.

Add the repo to the project. The user confirms it on a card; only a thread started after that has the repo.

_Done when_: the project lists both repos, and you have read the new one's default branch through GitHub.

## 4. Write the project's instructions

Do this before any thread starts: a thread gets the instructions as they were when it started.

Take the text from the onboarding page and fill in its blanks, changing nothing else. When the page has no such text, tell the user, leave the instructions as they are and go on with step 5.

Then read what the project's instructions hold now, because writing replaces all of it:

- **Empty:** show the user the text, and write it after their yes.
- **Not empty:** show the old text and one new text that keeps what is theirs, and write it after their yes.

From here on, follow these instructions yourself in this chat.

_Done when_: the instructions are written and read back, or the user has the text to paste, or knows that the page has none.

## 5. Have the repo onboarded

Start one thread for the page's steps (`start_thread`), or do them here when the session has no such tool. Give it the four answers in the user's own words, the repo, and the page to follow. What each step is, who does it and how a change reaches `main` are the page's and the home repo's to say. Every file change goes through a pull request that the user merges.

_Done when_: every step on the page is done, waits in a pull request, or is named as skipped with the page's reason.

## 6. Hand over

Send one message with:

- a table of the steps, each **done** or **waits on you**, with a link to what it waits on;
- an offer to start planning: the interview that turns the goal into a first plan, by whoever the instructions name for it. Start it only after the user's yes.

_Done when_: the user can see from that message alone what is left for them.
