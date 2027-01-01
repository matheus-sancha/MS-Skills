---
name: project-setup
description: Set up a new claude.ai project for a development, so its repo and its instructions follow the user's home repo. Use when the user asks to set up this claude.ai project, or to bring a new repo into their agent team.
---

# Project setup

The **home repo** holds the rules that every project of the user's follows. Its **onboarding page** says what a new project needs: the text for the project's instructions, the cloud environment, and the steps by which a repo joins. This skill is the order of work; the page is the source for everything else. Read it fresh on every run. Where the two differ, the page wins on what a project needs and how a repo joins; every yes this skill asks for, private by default, and the rule that no home-repo text goes into the new repo (step 5) stay.

- Home repo: `matheus-sancha/MS-Home`, unless the user names another.
- Onboarding page: `docs/onboarding.md` in it.

The user has already created the claude.ai project, since no tool can. The skill's place is that project's own chat, where the tools for project settings are (`get_project_settings`, `update_project_settings`).

The environment, the repos and the instructions are all in place before the first thread starts, because a thread keeps what the project held then.

When the user declines a call, or the session's permissions refuse it, stop and ask the user what they want instead. That holds for every call in these steps: don't try the same thing with another tool. A message that a call was denied or isn't allowed is a refusal, also when it comes back as an error.

## In a session without the settings tools

Only the user can change the project then. Do the steps below, with these differences:

- **Repos:** attach them to this session with `add_repo`, and ask the user to add both to the project's settings.
- **Instructions:** give the finished text in one code block to paste there. Say that it replaces what the settings hold now, so anything of theirs has to be kept by hand.
- **Environment:** name the one the page asks for, and ask the user to check it in the project's settings.
- **Before the first thread:** wait until the user says that all three are in place.

## 1. Read the onboarding page

Read the page, and every file it points to for a step you will take, through the GitHub connector, or with `gh` when that is missing or fails for a reason other than a refusal.

- The home repo can't be read: say that you want to add `<owner>/<home repo>` to this project, which opens it to all of the project's threads. Ask for a yes to that, for the name of their own home repo if it isn't this one, or to connect GitHub. After the yes, add it (`update_project_settings`). Stop until you can read it.
- The home repo has no onboarding page: ask the user where its steps are, and stop until you know.
- The page names a cloud environment: compare it with the project's own (`get_project_settings` gives its id, `get_environment` its name). When they differ, ask the user to change it in the project's settings.

_Done when_: you have read the page in this session, and the environment matches or the user knows which one to pick.

## 2. Settle four answers

Take what the user already said, and ask for the rest, one question per message:

1. **Name** of the development. Propose the repo name that follows from it.
2. **Goal**, in one or two sentences.
3. **Finish line**: what is true when it is done. A library that is never finished has none, and the page says what that changes.
4. **Repo**: one that exists, a new private one, or a new public one. Recommend private: it can go public later, while what was public once may have been copied. For one that exists, show its full `<owner>/<name>`. When the owner isn't the user, ask whether that is the repo they mean, because its files will be read beside the home repo.

Then show the four answers, what will be created, and the two repos that will be added to this project, and get one yes for all of it.

_Done when_: the user said one yes that covers the four answers, what will be created and the two repos to add.

## 3. Get the repo

- **It exists:** use it as it is.
- **It is new:** create it private, with a first commit, because a pull request needs a branch to go into. The name holds only letters, digits, `-`, `_` and `.`. Use the GitHub connector's `create_repository` with `private` and `autoInit` on. When the tool is missing, or fails for a reason other than a refusal, use `gh api user/repos -f name='<name>' -F private=true -F auto_init=true`. When neither way works, give the user the link `https://github.com/new?name=<name>&visibility=private`, ask them to tick **Add a README**, and wait.
- **It should be public:** the user makes that switch, under **Settings → General → Danger Zone** of the repo. Give the link, and go on meanwhile.

Add to the project whichever of the two repos it doesn't hold yet (`update_project_settings`). The user confirms each on a card.

_Done when_: the project lists both repos, or the user said they added them, and you have read the new one's default branch through GitHub.

## 4. Write the project's instructions

Take the text from the onboarding page and fill in its blanks, changing nothing else. When the page has no such text, tell the user, leave the instructions as they are and go on with step 5.

Then read what the project's instructions hold now, because writing replaces all of it:

- **Empty:** show the user the text, and write it after their yes.
- **Not empty:** show the old text and one new text that keeps what is theirs, and write it after their yes.

From here on, follow these instructions yourself in this chat.

_Done when_: the instructions are written and read back, or the user has the text to paste, or knows that the page has none.

## 5. Have the repo onboarded

First check the environment once more, as in step 1. Start no thread until it is the one the page names; without the settings tools, the user's word is enough.

Then start one thread for the page's steps (`start_thread`), or do them here when the session has no such tool. Give it the four answers in the user's own words, the repo, and the page to follow. What each step is, who does it and how a change reaches `main` are the page's and the home repo's to say. Every file change goes through a pull request that the user merges.

Tell the thread whether the repo is or will be public, and that nothing from the private home repo is copied into the new repo, its pull requests and issues included. That holds for a private repo too, because its whole history is readable on the day it goes public.

_Done when_: every step on the page is done, waits in a pull request, or is named as skipped with the page's reason.

## 6. Hand over

Send one message with:

- a table of the steps, each **done** or **waits on you**, with a link to what it waits on;
- an offer to start planning: the interview that turns the goal into a first plan, by whoever the instructions name for it, or with the `grilling` skill when they name nobody. Start it only after the user's yes.

_Done when_: the user can see from that message alone what is left for them.
