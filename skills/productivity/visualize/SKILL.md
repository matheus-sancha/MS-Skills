---
name: visualize
description: Visualize how something works as an explainer — one standalone, offline HTML page, a 3D cutaway or a 2D step-through instrument. Use when someone wants a machine, object, algorithm or concept explained visually, animated or step by step.
---

# Visualize

Turn a one-line request ("explain how X works") into one **explainer**: a standalone HTML page that opens offline, built with the MS-Visualize engine, checked in headless Chrome and signed off by two verifiers that never saw the build. This skill drives the engine; the engine's manuals hold the craft.

## Paths

| Name | Path | Holds |
|---|---|---|
| `VIZ` | `~/.ms-visualize/engine` | The engine: one clone of `matheus-sancha/MS-Visualize`, reused by every build |
| `W` | `~/.ms-visualize/builds/<slug>` | One explainer's model, scene, build script, shots and review |
| page | `$W/dist/<slug>.html` | The explainer |

`<slug>` is the topic in kebab-case (`lru-cache`, `jet-engine`). Everything the build writes lands under `~/.ms-visualize/`, outside the repo you were called from. The clone stays read-only, so it can always fast-forward. Set `VIZ` and `W` in every shell command; variables don't carry between them.

## Steps

1. **Install the engine.** It needs Node.js 24 or later: when `node --version` is older and `nvm` exists, as in a Claude Code cloud session, run `nvm install 24` once and start every later command with `nvm use 24 >/dev/null &&`. Then clone on first use, and reuse the clone after:
   ```sh
   VIZ="$HOME/.ms-visualize/engine"
   if [ -d "$VIZ/.git" ]; then git -C "$VIZ" pull --ff-only
   else git clone https://github.com/matheus-sancha/MS-Visualize.git "$VIZ"; fi
   npx --yes pnpm@11 --dir "$VIZ" install --frozen-lockfile
   ```
   When only the pull fails, build with the clone as it is and say so in the report. Chrome comes from one setting, `CHROME_PATH`: unset, it is the cloud session's Chromium; anywhere else, set it to a Chrome or Chromium executable.
   _Done when_: the install exits 0 under Node 24 or later.

2. **Read the manuals** in `$VIZ/references/`: `studio-engines.md`, `studio-director.md` and `studio-qa.md`. `studio-qa.md` is the pipeline these steps run; its Stages 1 and 2 govern the plan and the code: real-world grounding for named objects, the closest flagship scene read first, one focused builder. The engine's root `SKILL.md` is upstream's multi-harness version of the same pipeline; where it differs on paths, dispatch or retries, this skill wins.
   _Done when_: all three are read.

3. **Route and scaffold.** **Engine A**, the 3D cutaway, takes physical objects and machines: anything whose parts sit in space. **Engine C**, the 2D instrument, takes abstract topics: algorithms, data structures, protocols, ML, math.
   ```sh
   node "$VIZ/scripts/new-studio.mjs" <slug> --topic "<the request>" --dir "$W" [--engine A|C]
   ```
   The router picks the engine from the topic. Pass `--engine` when it refuses a low-confidence topic, or when its pick breaks the rule above.
   _Done when_: `$W` holds `model.mjs`, `model.test.mjs`, `scene.mjs` and `build.mjs`.

4. **Build.** Write the four files per `studio-qa.md` Stage 2, then run this, fixing until it exits 0 (the limit is under Two strikes):
   ```sh
   node --test "$W/model.test.mjs" && node "$W/build.mjs"
   ```
   _Done when_: the page exists and the model tests pass.

5. **Check in Chrome.**
   ```sh
   node "$VIZ/scripts/check-studio.mjs" "$W/dist/<slug>.html" --shots "$W/shots"
   ```
   _Done when_: it exits 0 and `$W/shots` holds its four PNGs.

6. **Review with two fresh verifiers.** Round `<n>` starts at 1.
   ```sh
   node "$VIZ/scripts/studio-review.mjs" brief "$W/dist/<slug>.html" --shots "$W/shots" \
     --model "$W/model.mjs" --round <n> | tee "$W/brief.txt"
   ```
   The brief holds two prompts, VERIFIER 1 (concept and physics) and VERIFIER 2 (visuals, PNGs only), and the `review.json` schema with the build's hashes. Dispatch both verifiers with the `Agent` tool, in one message so they run in parallel. Each is a new agent with a read-only type (`Explore`), on the strongest model the tool offers, given its prompt verbatim and nothing else from this build. Each returns one JSON verdict. Write `$W/review.json` from the brief's schema, with `"reviewer": "independent"`, `"round": <n>`, and the two verdicts copied as returned into `conceptual` and `visual`.
   When either verdict lists `blockers`: fix them all, rerun steps 4 and 5, and review again as round 2 with two new agents. Record `nits`; they never block.
   Without an `Agent` tool (you are a sub-agent yourself), the verifiers can't run: stop and report `$W/brief.txt` to your caller.
   _Done when_: both verdicts say `pass` with no blockers, in `$W/review.json`.

7. **Seal.**
   ```sh
   node "$VIZ/scripts/studio-review.mjs" verify "$W/dist/<slug>.html" --review "$W/review.json" \
     --shots "$W/shots" --model "$W/model.mjs"
   ```
   _Done when_: it exits 0. The seal binds the verdicts to this exact page, model and shots.

8. **Voice and final check.**
   ```sh
   node "$VIZ/scripts/studio-voice.mjs" --from-html "$W/dist/<slug>.html" --out "$W/voice.json" \
     && node "$W/build.mjs" \
     && node "$VIZ/scripts/check-studio.mjs" "$W/dist/<slug>.html" --fast
   ```
   When the request asks for no voice, drop the `studio-voice` command and keep the rebuild and the check.
   _Done when_: the chain exits 0.

9. **Deliver.** Report the page's path, its engine, `$W/review.json`, and the pass line of steps 5, 7 and 8. When the request names a destination, copy the page there: one HTML file, nothing else from `$W` or `$VIZ`.
   _Done when_: the report names all four, and the page is at the named destination, if one was named.

## Two strikes

Every check and review is a **gate**: the install (step 1), the Chrome check (5), the review (6), the seal (7) and the final check (8). Step 4 is authoring, not a gate, but it has a limit: five failed runs of its command in a row count as a second strike.

A gate's first failure is a strike: fix the cause, then rerun from step 4 (from step 1 for the install). When the same gate fails a second time, anywhere in this build, stop: make no further fix and deliver no page. Review rounds count across the whole build, whatever sent it back to review: a seal or final-check failure makes the next review round 2, and a build that would need a third round stops there. Report instead:

- the gate and the command that failed,
- the lines of output that show the failure, or the verifiers' blockers,
- what the first fix changed,
- `$W`, so the next attempt starts from this build.
