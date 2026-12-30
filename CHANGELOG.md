# Changelog

All notable changes to el-capitan are recorded here, grouped under the
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) section names (Added, Changed, Removed,
Fixed), and versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

[release-please](https://github.com/googleapis/release-please) writes each entry from the
conventional commits merged to `main` and opens a release pull request; merging it updates
`VERSION`, this file and the tag. Edit an entry in that pull request, not here.

## [0.12.0](https://github.com/crespocarlos/el-capitan/compare/v0.11.0...v0.12.0) (2026-12-30)


### Added

* address a review without asking for approval first ([#299](https://github.com/crespocarlos/el-capitan/issues/299)) ([5aa2f54](https://github.com/crespocarlos/el-capitan/commit/5aa2f54dac9ab333c9e5d8cac616f920933613ab))
* check written rules and conventions in a review lens of their own ([#302](https://github.com/crespocarlos/el-capitan/issues/302)) ([ce04acb](https://github.com/crespocarlos/el-capitan/commit/ce04acbe9cb1c70e9777c73dd742dcd2c14a512e))


### Fixed

* keep every conventions finding in a review ([#303](https://github.com/crespocarlos/el-capitan/issues/303)) ([76f3d16](https://github.com/crespocarlos/el-capitan/commit/76f3d160a59fc70dde2a67b7f5afad679789b163))
* name the review skills in the block install writes ([#301](https://github.com/crespocarlos/el-capitan/issues/301)) ([e0aab30](https://github.com/crespocarlos/el-capitan/commit/e0aab30a771833217cb30ee0a860dc7bde6847fc))

## [0.11.0](https://github.com/crespocarlos/el-capitan/compare/v0.10.0...v0.11.0) (2026-12-27)


### ⚠ BREAKING CHANGES

* install.sh no longer takes --addon. An install made with --addon owner counts as a yes; files in another addons/<name>/ move to addon/.

### Added

* ask about add-ons at install and keep them in one folder ([#292](https://github.com/crespocarlos/el-capitan/issues/292)) ([927c481](https://github.com/crespocarlos/el-capitan/commit/927c4816e8dd91080005837576fb5e41ef0811d4))
* message my phone when an agent waits for an answer ([#295](https://github.com/crespocarlos/el-capitan/issues/295)) ([399dcad](https://github.com/crespocarlos/el-capitan/commit/399dcad6edbd0f2918a2463665d90bb90f22db3b))
* ship one core rule and make the reply style an add-on ([#296](https://github.com/crespocarlos/el-capitan/issues/296)) ([0866a2e](https://github.com/crespocarlos/el-capitan/commit/0866a2eb541cc63b55cffe255d0df913eded753d))
* show every harness's work by branch with elcap watch ([#297](https://github.com/crespocarlos/el-capitan/issues/297)) ([f5a5013](https://github.com/crespocarlos/el-capitan/commit/f5a501319e008cc7c197a858f9a26d4fbd369ff3))
* show only ongoing work in elcap watch, by whose move it is ([#298](https://github.com/crespocarlos/el-capitan/issues/298)) ([a7eaec7](https://github.com/crespocarlos/el-capitan/commit/a7eaec75686a8d43cc65bdfef3c304a0d9bea8f7))

## [0.10.0](https://github.com/crespocarlos/el-capitan/compare/v0.9.1...v0.10.0) (2026-12-27)


### Added

* ask for less and say what needs doing in install and doctor ([#290](https://github.com/crespocarlos/el-capitan/issues/290)) ([5fdfbed](https://github.com/crespocarlos/el-capitan/commit/5fdfbed2df495d1fc8c59457ce7548993f94bd43))


### Changed

* tighten the review and resolve prompts ([#289](https://github.com/crespocarlos/el-capitan/issues/289)) ([ed531ce](https://github.com/crespocarlos/el-capitan/commit/ed531ce6461af49f62040fd565358d1b61fd4560))

## [0.9.1](https://github.com/crespocarlos/el-capitan/compare/v0.9.0...v0.9.1) (2026-12-26)


### Fixed

* drop the tool approvals left behind by the old Codex servers ([#285](https://github.com/crespocarlos/el-capitan/issues/285)) ([20ca8ed](https://github.com/crespocarlos/el-capitan/commit/20ca8ed6df8e4d4308239c4c413d508d4ef01579))

## [0.9.0](https://github.com/crespocarlos/el-capitan/compare/v0.8.2...v0.9.0) (2026-12-26)


### Added

* **lint:** engine names no persona, agent files keep declared headings ([#282](https://github.com/crespocarlos/el-capitan/issues/282)) ([5f1bfd5](https://github.com/crespocarlos/el-capitan/commit/5f1bfd5cc8fdab7e78b2d605017c83eae7e6f6bf))

## [0.8.2](https://github.com/crespocarlos/el-capitan/compare/v0.8.1...v0.8.2) (2026-12-26)


### Changed

* name the review workers in the personas registry ([#280](https://github.com/crespocarlos/el-capitan/issues/280)) ([c805954](https://github.com/crespocarlos/el-capitan/commit/c805954aed0faf20680682a6d9a97ed5d1cd478f))

## [0.8.1](https://github.com/crespocarlos/el-capitan/compare/v0.8.0...v0.8.1) (2026-12-26)


### Changed

* remove the bash shell guard ([#279](https://github.com/crespocarlos/el-capitan/issues/279)) ([19e0487](https://github.com/crespocarlos/el-capitan/commit/19e0487c6f1e1f58fcffd9fdbd1ce7e5e38fe324))

## [0.8.0](https://github.com/crespocarlos/el-capitan/compare/v0.7.5...v0.8.0) (2026-12-26)


### Added

* bound the drift across light follow-up reviews ([#275](https://github.com/crespocarlos/el-capitan/issues/275)) ([9d9c0f8](https://github.com/crespocarlos/el-capitan/commit/9d9c0f87c5915908fca625d7c310f13f564a515c))

## [0.7.5](https://github.com/crespocarlos/el-capitan/compare/v0.7.4...v0.7.5) (2026-12-26)


### Changed

* run the source-edit guard in Python ([#273](https://github.com/crespocarlos/el-capitan/issues/273)) ([244cb02](https://github.com/crespocarlos/el-capitan/commit/244cb0283b5a0b1c49f4fece3706071ede646fa9))

## [0.7.4](https://github.com/crespocarlos/el-capitan/compare/v0.7.3...v0.7.4) (2026-12-26)


### Changed

* run the credentials guard in Python ([#272](https://github.com/crespocarlos/el-capitan/issues/272)) ([e3964b5](https://github.com/crespocarlos/el-capitan/commit/e3964b516f535345915368cb1c2da3fb8ccc80bc))
* run the git and gh guards in Python ([#270](https://github.com/crespocarlos/el-capitan/issues/270)) ([66924be](https://github.com/crespocarlos/el-capitan/commit/66924be2a61e8e3a7d307c4b9a53b437bf094395))

## [0.7.3](https://github.com/crespocarlos/el-capitan/compare/v0.7.2...v0.7.3) (2026-12-26)


### Changed

* read the agent root from one setting ([#265](https://github.com/crespocarlos/el-capitan/issues/265)) ([faf4f19](https://github.com/crespocarlos/el-capitan/commit/faf4f19f4f4aaafeb9c4300fae400afa29e68755))
* run the commit-format guard in Python ([#266](https://github.com/crespocarlos/el-capitan/issues/266)) ([ec64b9c](https://github.com/crespocarlos/el-capitan/commit/ec64b9c7710238a460d17355d8f096ee81abe169))

## [0.7.2](https://github.com/crespocarlos/el-capitan/compare/v0.7.1...v0.7.2) (2026-12-26)


### Fixed

* find shfmt beside the interpreter when PATH and HOME have none ([#267](https://github.com/crespocarlos/el-capitan/issues/267)) ([d221c42](https://github.com/crespocarlos/el-capitan/commit/d221c42a9c35f2dbc87cbf937835791b955f1371))

## [0.7.1](https://github.com/crespocarlos/el-capitan/compare/v0.7.0...v0.7.1) (2026-12-26)


### Changed

* run the owner-only and launchers guards in Python ([#264](https://github.com/crespocarlos/el-capitan/issues/264)) ([7659e11](https://github.com/crespocarlos/el-capitan/commit/7659e1175fddc7f52e47a911678be0e20be27e30))
* split the test suites from the evals ([#262](https://github.com/crespocarlos/el-capitan/issues/262)) ([e1303f7](https://github.com/crespocarlos/el-capitan/commit/e1303f75c017a602e8294011df648586b5eb6a5d))

## [0.7.0](https://github.com/crespocarlos/el-capitan/compare/v0.6.0...v0.7.0) (2026-12-26)


### Added

* add a skill that onboards a repository ([#260](https://github.com/crespocarlos/el-capitan/issues/260)) ([6f24a74](https://github.com/crespocarlos/el-capitan/commit/6f24a746059283113af599621ccd6a37eaf8b60e))

## [0.6.0](https://github.com/crespocarlos/el-capitan/compare/v0.5.7...v0.6.0) (2026-12-26)


### Added

* add Codex and Cursor plugin manifests ([#257](https://github.com/crespocarlos/el-capitan/issues/257)) ([37c52be](https://github.com/crespocarlos/el-capitan/commit/37c52be91c3f2d691031e2813fe225e4c7cffd4a))


### Changed

* remove the deleted builder's leftovers from the engine ([#259](https://github.com/crespocarlos/el-capitan/issues/259)) ([067c16b](https://github.com/crespocarlos/el-capitan/commit/067c16b086b4314f0e1a6dd6aa50bc955a8d032c))

## [0.5.7](https://github.com/crespocarlos/el-capitan/compare/v0.5.6...v0.5.7) (2026-12-26)


### Changed

* remove the crew name from commands, modules and env ([#255](https://github.com/crespocarlos/el-capitan/issues/255)) ([af1b145](https://github.com/crespocarlos/el-capitan/commit/af1b14532f2159364f95a1d8dcf3dea111e071d9))

## [0.5.6](https://github.com/crespocarlos/el-capitan/compare/v0.5.5...v0.5.6) (2026-12-26)


### Fixed

* **hooks:** ask four times and cover more files in the skill gate ([#253](https://github.com/crespocarlos/el-capitan/issues/253)) ([a07d781](https://github.com/crespocarlos/el-capitan/commit/a07d781dcddec6ecbfc7fbeee8b08ea05148528a))

## [0.5.5](https://github.com/crespocarlos/el-capitan/compare/v0.5.4...v0.5.5) (2026-12-26)


### Changed

* finish the rename (skills, elcap command, MCP names) ([#250](https://github.com/crespocarlos/el-capitan/issues/250)) ([b95fcf7](https://github.com/crespocarlos/el-capitan/commit/b95fcf76687706676b4e0de193a2f138d9addbeb))

## [0.5.4](https://github.com/crespocarlos/el-capitan/compare/v0.5.3...v0.5.4) (2026-12-26)


### Changed

* flatten src/crew into src ([#245](https://github.com/crespocarlos/el-capitan/issues/245)) ([dbcea24](https://github.com/crespocarlos/el-capitan/commit/dbcea2459058dfe1458c6de585446cd1eb26d028))

## [0.5.3](https://github.com/crespocarlos/el-capitan/compare/v0.5.2...v0.5.3) (2026-12-26)


### Changed

* **review:** fetch unchanged PR files on demand, not by guess ([#239](https://github.com/crespocarlos/el-capitan/issues/239)) ([b479bee](https://github.com/crespocarlos/el-capitan/commit/b479bee5d9bc8c67c98fb36b104edaa25c31a6a3))

## [0.5.2](https://github.com/crespocarlos/el-capitan/compare/v0.5.1...v0.5.2) (2026-12-26)


### Changed

* **review:** find changed signatures in any language ([#237](https://github.com/crespocarlos/el-capitan/issues/237)) ([e82283e](https://github.com/crespocarlos/el-capitan/commit/e82283e7c154d80a5ad1eee239fd78fa0a7f0d73))
* **review:** fold review_usage into review_metrics ([#236](https://github.com/crespocarlos/el-capitan/issues/236)) ([33e7496](https://github.com/crespocarlos/el-capitan/commit/33e7496c0e33b9816ed5843b8f0bc7ac4d7be731))

## [0.5.1](https://github.com/crespocarlos/el-capitan/compare/v0.5.0...v0.5.1) (2026-12-26)


### Changed

* **commit:** move review_commit to core and drop its trailer ([#233](https://github.com/crespocarlos/el-capitan/issues/233)) ([3b86899](https://github.com/crespocarlos/el-capitan/commit/3b86899fa6b6a0ef42c6a125499d0936a5b57050))
* **review:** regroup render, report and consolidate ([#234](https://github.com/crespocarlos/el-capitan/issues/234)) ([65190b6](https://github.com/crespocarlos/el-capitan/commit/65190b661fdc1480569cfe9318312fb977730584))
* **usage:** move token and cost measuring out of the review package ([#232](https://github.com/crespocarlos/el-capitan/issues/232)) ([bc2cbec](https://github.com/crespocarlos/el-capitan/commit/bc2cbec36e7e56762866931bde428e4d8268ed6a))

## [0.5.0](https://github.com/crespocarlos/el-capitan/compare/v0.4.0...v0.5.0) (2026-12-26)


### Added

* **memory:** prune session telemetry older than 30 days at install ([#229](https://github.com/crespocarlos/el-capitan/issues/229)) ([f2d0217](https://github.com/crespocarlos/el-capitan/commit/f2d021741adfb159e0c5d10ed85260d88da87ff2))


### Changed

* **github:** one gh_message for a failed gh call's error text ([#230](https://github.com/crespocarlos/el-capitan/issues/230)) ([9485d07](https://github.com/crespocarlos/el-capitan/commit/9485d072f746dcf5f4b930b846c475f56c72249a))

## [0.4.0](https://github.com/crespocarlos/el-capitan/compare/v0.3.0...v0.4.0) (2026-12-25)


### Added

* **memory:** rank recall by what citing each unit showed ([#228](https://github.com/crespocarlos/el-capitan/issues/228)) ([9a02dd6](https://github.com/crespocarlos/el-capitan/commit/9a02dd61a8160b457cf28b02aedf38f1c6273e62))
* **review:** reviewer-style findings and an entry skill ([#227](https://github.com/crespocarlos/el-capitan/issues/227)) ([28ca681](https://github.com/crespocarlos/el-capitan/commit/28ca6817c69dcba1988a84e3095b095af445ab63))

## [0.3.0](https://github.com/crespocarlos/el-capitan/compare/v0.2.1...v0.3.0) (2026-12-25)


### Added

* **review:** open the report with its outcome and finding counts ([#221](https://github.com/crespocarlos/el-capitan/issues/221)) ([4c857f6](https://github.com/crespocarlos/el-capitan/commit/4c857f6e652a765996e9f2fccce01906ec6fb1af))


### Fixed

* **ci:** keep uv.lock's version in step and cache the previous deps ([#224](https://github.com/crespocarlos/el-capitan/issues/224)) ([2fc8bdb](https://github.com/crespocarlos/el-capitan/commit/2fc8bdb3c179aa3cd02e0e26535784c6cce25118))

## [0.2.1](https://github.com/crespocarlos/el-capitan/compare/v0.2.0...v0.2.1) (2026-12-25)


### Fixed

* **release:** bring pyproject, lock and plugin versions to 0.2.0 ([#218](https://github.com/crespocarlos/el-capitan/issues/218)) ([a7a94b2](https://github.com/crespocarlos/el-capitan/commit/a7a94b2dcf899d880c091aa93ce867f8f5854cda))


### Changed

* **lookups:** take the docs server from config, not a catalog name ([#219](https://github.com/crespocarlos/el-capitan/issues/219)) ([815b057](https://github.com/crespocarlos/el-capitan/commit/815b057067680d0493de6feb8f7f746b57bfc827))

## [0.2.0](https://github.com/crespocarlos/el-capitan/compare/v0.1.0...v0.2.0) (2026-12-25)


### ⚠ BREAKING CHANGES

* **review:** crew_review_record_outcome takes `decisions` instead of one finding's fields.

### Added

* **agents:** skills by need, shared spec recall, prior outcomes, and a capability map lint keeps current ([78f7e7d](https://github.com/crespocarlos/el-capitan/commit/78f7e7dc46bae688a52dfa3875434ff9e3f5d7a9))
* **agents:** skills by need, shared spec recall, prior outcomes, and a capability map lint keeps current ([b3728e6](https://github.com/crespocarlos/el-capitan/commit/b3728e6b840d5877510d656ffb0bf1436a8b6779))
* **agents:** skills by need, shared spec recall, prior outcomes, and a capability map lint keeps current ([ea0e141](https://github.com/crespocarlos/el-capitan/commit/ea0e141752811f4ca7897d0c09382adc21e0a0cc))
* **agents:** skills by need, shared spec recall, prior outcomes, and a capability map lint keeps current ([147b3b9](https://github.com/crespocarlos/el-capitan/commit/147b3b935965c1d3af6bbea38e5edb836b3b5470))
* capture every crew agent's reply and usage, in Cursor and Claude Code (Cursor speed phase B) ([3a07386](https://github.com/crespocarlos/el-capitan/commit/3a07386d927a54bc21a2aba42da7d096f0fcd646))
* capture every crew agent's reply and usage, in Cursor and Claude Code (Cursor speed phase B) ([50f16da](https://github.com/crespocarlos/el-capitan/commit/50f16daa84a2f55cd94c042dfaa9ff21bb14c88c))
* **codex:** capture reviewer replies from Codex rollouts; record the dispatching harness ([13db0af](https://github.com/crespocarlos/el-capitan/commit/13db0af8057e553cdd6bfecfa7ddd3efd06bcf64))
* **codex:** capture reviewer replies from Codex rollouts; record the dispatching harness ([8652e4b](https://github.com/crespocarlos/el-capitan/commit/8652e4bdcd5284f43d3d7efa7c461c677ac2b60d))
* **codex:** capture reviewer replies from Codex rollouts; record the dispatching harness ([833e74f](https://github.com/crespocarlos/el-capitan/commit/833e74f54cb8866f95273920b55a25774523b661))
* **crew:** add quick, debug and handoff skills; extract spec-writing ([cf69cfd](https://github.com/crespocarlos/el-capitan/commit/cf69cfd45a9fbc4215c46b2b19449ad7ba626a62))
* **crew:** crew agents reach your docs and code-search MCP servers, and nothing else ([5dfcf13](https://github.com/crespocarlos/el-capitan/commit/5dfcf137419f77677e5d68fe78be8f89b42d6c53))
* **crew:** crew memory is the only memory; install covers every Claude config dir ([62185ec](https://github.com/crespocarlos/el-capitan/commit/62185ec955ffd526e1a1d8ccf2650d04d21b3edd))
* **crew:** crew memory is the only memory; install covers every Claude config dir ([6e4d532](https://github.com/crespocarlos/el-capitan/commit/6e4d5323d79bf91604944b8818e17f766707e6bd))
* **crew:** default repo scope in config, PR lookup on forks, one crew ls --json shape ([1b1fe10](https://github.com/crespocarlos/el-capitan/commit/1b1fe10c38fa949af3aeef24946599b4c71f0fcf))
* **crew:** default repo scope in config, PR lookup on forks, one crew ls --json shape ([c3dd494](https://github.com/crespocarlos/el-capitan/commit/c3dd49495dc59f2c94ca8c6bf6aac8027afbfacf))
* **crew:** DONE when a PR is open; TUI shows issue, PR, progress and activity ([d98fbb2](https://github.com/crespocarlos/el-capitan/commit/d98fbb2ed9bcbeb43d9cab32a57d53388e799815))
* **crew:** DONE when a PR is open; TUI shows issue, PR, progress and activity ([cf72e5c](https://github.com/crespocarlos/el-capitan/commit/cf72e5c4e81b69ca8c15e7b34e877aacac3a1c4d))
* **crew:** every agent can consult the configured MCP servers; doctor reports them correctly ([605e5b2](https://github.com/crespocarlos/el-capitan/commit/605e5b2f773c021d1c2b0a4bc255b646aeaebdf3))
* **crew:** every agent can consult the configured MCP servers; doctor reports them correctly ([b6f90e4](https://github.com/crespocarlos/el-capitan/commit/b6f90e434b4c434613306e68ab23c77c79975f44))
* **crew:** harden landing, gate verification and the review trail ([43cc144](https://github.com/crespocarlos/el-capitan/commit/43cc144e96c1f2c3bacdbccb9163577dae7f6ab1))
* **crew:** harden landing, gate verification and the review trail ([4420b30](https://github.com/crespocarlos/el-capitan/commit/4420b30f9bc9da39756a86c94d257f23f6460849))
* **crew:** one command ships a task (hardening phase 2) ([b888248](https://github.com/crespocarlos/el-capitan/commit/b888248e38a0cac662f42ca506512e19477321ea))
* **crew:** one command ships a task (hardening phase 2) ([a2b7eb7](https://github.com/crespocarlos/el-capitan/commit/a2b7eb74a7036943e7bed4f051fc0dea8b686ed8))
* **crew:** read-only agents get an install-rendered MCP allowlist; merge main ([2f05b59](https://github.com/crespocarlos/el-capitan/commit/2f05b59170231c16b906ff00793b900cca4d3ba8))
* **crew:** read-only agents render their docs and code-search MCP servers; stale copies refresh at session start ([f73be59](https://github.com/crespocarlos/el-capitan/commit/f73be593d6441892cb08d3fa8cc7da4e60b3946a))
* **crew:** record every PR on its task, capture reviewer replies, record token usage ([a051a1d](https://github.com/crespocarlos/el-capitan/commit/a051a1da9b2d789f814147a5651c95642f6e4439))
* **crew:** record every PR on its task, capture reviewer replies, record token usage ([be15c8e](https://github.com/crespocarlos/el-capitan/commit/be15c8e68bcd144baea13efb652d600c7c041997))
* **crew:** uninstall, doctor, gc, ls filters and report ([e2320d0](https://github.com/crespocarlos/el-capitan/commit/e2320d0efc5b5177e116b903c77d7c979fa7a9f8))
* **crew:** uninstall, doctor, gc, ls filters and report ([30dfeb0](https://github.com/crespocarlos/el-capitan/commit/30dfeb0e5447314d4009c182fbf3cb78252a2ce8))
* e2e tests ([7f13949](https://github.com/crespocarlos/el-capitan/commit/7f13949c495a410f3923f5396d4bd05adcd10d82))
* e2e tests ([8348d21](https://github.com/crespocarlos/el-capitan/commit/8348d217182b75d69453d99210dd311a63433dc9))
* **evals:** a plain-reviewer arm beside the personas ([0c75fb9](https://github.com/crespocarlos/el-capitan/commit/0c75fb98fd0468d4e1d1e6ae3bf6628726801cfd))
* **evals:** a plain-reviewer arm beside the personas ([1664529](https://github.com/crespocarlos/el-capitan/commit/1664529536343bd9f9cdc8369d9f2f42e3e8c54f))
* **eval:** seeded-defect reviewer eval and lens questions (hardening phase 3, part 1) ([d0fed38](https://github.com/crespocarlos/el-capitan/commit/d0fed384c5fcaeb9c37e03b9540393de247f93fa))
* **eval:** seeded-defect reviewer eval and lens questions (hardening phase 3, part 1) ([20cf83b](https://github.com/crespocarlos/el-capitan/commit/20cf83bb3b5c8d6e2ee0b4c048e1fb93d65e132d))
* **evals:** reviewer bar fails only on confirmed misses; runs record model and cost ([#147](https://github.com/crespocarlos/el-capitan/issues/147)) ([4a75b61](https://github.com/crespocarlos/el-capitan/commit/4a75b61d7f999da0756007590daeb89c86de33c8))
* **evals:** run the general reviewer on every case ([#184](https://github.com/crespocarlos/el-capitan/issues/184)) ([9f6cae7](https://github.com/crespocarlos/el-capitan/commit/9f6cae7cc05433ce83c397dcde3275625ed713b1))
* flows match the architecture diagram: resolve reviews before it pushes, implement chains into review ([cf5d808](https://github.com/crespocarlos/el-capitan/commit/cf5d808461b2d75a472c381bf679f7ef1c17b721))
* flows match the architecture diagram: resolve reviews before it pushes, implement chains into review ([b0c2c20](https://github.com/crespocarlos/el-capitan/commit/b0c2c202acf2e8ce6ed7523adac5dd4c5efad2e3))
* harness adapters, one crew-hook entry, Cursor local plugin (Phase 4) ([03c798b](https://github.com/crespocarlos/el-capitan/commit/03c798b883e840e558fbc982172b5a000f0b2a6a))
* harness adapters, one crew-hook entry, Cursor local plugin (Phase 4) ([cbe5807](https://github.com/crespocarlos/el-capitan/commit/cbe58070d47347c16cd2a3902233a21404466160))
* harness adapters, one crew-hook entry, Cursor local plugin (Phase 4) ([db520ae](https://github.com/crespocarlos/el-capitan/commit/db520aef7b723af25d97b1d172056f91081f59ed))
* harness adapters, one crew-hook entry, Cursor local plugin (Phase 4) ([acdb148](https://github.com/crespocarlos/el-capitan/commit/acdb1489b8edb4f334c9c5435fdda1526e9d66ce))
* harness adapters, one crew-hook entry, Cursor local plugin (Phase 4) ([2f0b8c1](https://github.com/crespocarlos/el-capitan/commit/2f0b8c1d8aa1f6ac21f4bcd925738cb9c43f83fa))
* **hooks:** deny resuming a builder that already reported; count resumes in crew report ([#150](https://github.com/crespocarlos/el-capitan/issues/150)) ([bd9d996](https://github.com/crespocarlos/el-capitan/commit/bd9d99640d0befee7ee7043081dc8fd63d20edd8))
* **implement:** cap builder runs at three tasks and report handoffs ([#159](https://github.com/crespocarlos/el-capitan/issues/159)) ([4d6bfbd](https://github.com/crespocarlos/el-capitan/commit/4d6bfbd4ee90a04037d3f9c30c307f72c9f53a85))
* improve cost ([1ae796e](https://github.com/crespocarlos/el-capitan/commit/1ae796ec0fc53823f14168b1c59a7af173d0e9c4))
* improve reviewers ([7f05a89](https://github.com/crespocarlos/el-capitan/commit/7f05a8941644e8c7b52922ba406d45ac368be337))
* improvments ([aabe744](https://github.com/crespocarlos/el-capitan/commit/aabe744d25b8e82967185fcc7126fcc0a5e0bc78))
* **install:** --dry-run lists every write, backup and deletion through the real code path; doctor shows tested harness versions ([d90b5f6](https://github.com/crespocarlos/el-capitan/commit/d90b5f6c7da4d3bbaa462dab46ba232af83c1a54))
* **install:** --dry-run lists every write, backup and deletion through the real code path; doctor shows tested harness versions ([d11f826](https://github.com/crespocarlos/el-capitan/commit/d11f826819285bf16b744bc0e33a5ff1815c5700))
* **install:** owner-specific rules and skills move to an opt-in add-on ([#151](https://github.com/crespocarlos/el-capitan/issues/151)) ([6dad6fd](https://github.com/crespocarlos/el-capitan/commit/6dad6fd639d90bb94c055d49ac948bd4d86872ce))
* **lint:** guard prompts against running git for repo facts ([d6ab274](https://github.com/crespocarlos/el-capitan/commit/d6ab27459679efc28ffa14bdb2479e48d63d17c3))
* MCP servers discovered from the harness configs; one owner-only role map; per-repo roles for every crew agent and skill ([84ff99c](https://github.com/crespocarlos/el-capitan/commit/84ff99c03e3b07d8573479768dc7f79834c47b9b))
* MCP servers discovered from the harness configs; one owner-only role map; per-repo roles for every crew agent and skill ([20eeeab](https://github.com/crespocarlos/el-capitan/commit/20eeeab95758c0e4450c97f91975d4a31e634920))
* next steps follow the facts, from one table, through every stage tool and crew_next_step ([31abd68](https://github.com/crespocarlos/el-capitan/commit/31abd68be1d7fa77406402ce53b2424a385b596c))
* next steps follow the facts, from one table, through every stage tool and crew_next_step ([f690423](https://github.com/crespocarlos/el-capitan/commit/f690423cbdf93fb57b026ed901b63cd8d5322d46))
* output ([ac5ff01](https://github.com/crespocarlos/el-capitan/commit/ac5ff014ffce7e610dee215a35563d03a51f16ee))
* **pipeline:** close the lifecycle and add prompt evals ([e30670f](https://github.com/crespocarlos/el-capitan/commit/e30670fec990dfa25acfa4a35a899111c3d6b456))
* **plan:** add a builder briefing to forked plans ([#207](https://github.com/crespocarlos/el-capitan/issues/207)) ([3a8136c](https://github.com/crespocarlos/el-capitan/commit/3a8136c55bf46f3391b334588bb1d899b1d73cf1))
* **plan:** builder-only self-check and review excerpt rule ([#206](https://github.com/crespocarlos/el-capitan/issues/206)) ([b612fdd](https://github.com/crespocarlos/el-capitan/commit/b612fdd0ad4dc9e2234e08f506b2a33420afac9c))
* **plan:** chat checkpoint, step 1 recall, class on fixed outcomes ([#205](https://github.com/crespocarlos/el-capitan/issues/205)) ([548401a](https://github.com/crespocarlos/el-capitan/commit/548401a184ad6cffa44d6ef183d8ca78791e1330))
* **plan:** plan-style skill and mechanical or call address rows ([#204](https://github.com/crespocarlos/el-capitan/issues/204)) ([57d3a0c](https://github.com/crespocarlos/el-capitan/commit/57d3a0c20731dcd203a423dccec71efe3ce10414))
* **progress:** mirror workflow steps in the harness task panel ([700af8c](https://github.com/crespocarlos/el-capitan/commit/700af8c49fb80bd896f0aef02e29ac240bc8d317))
* **progress:** mirror workflow steps in the harness task panel ([8e72f5c](https://github.com/crespocarlos/el-capitan/commit/8e72f5c25610da6e1393e842b78c9bded7a07979))
* **report:** review in numbers per repository, with definition, n, window and source ([4f46776](https://github.com/crespocarlos/el-capitan/commit/4f46776591ce31b093c150daa95e5b9392d2a607))
* **report:** review in numbers per repository, with definition, n, window and source ([d79a1ac](https://github.com/crespocarlos/el-capitan/commit/d79a1ac353ea4d8fc8ac91aac641caab5679cc3f))
* **resolve:** plan failing checks and follow up on a PR by its status ([#213](https://github.com/crespocarlos/el-capitan/issues/213)) ([17360f2](https://github.com/crespocarlos/el-capitan/commit/17360f2ccefbffcdb344d9f58139da46a63ecb3b))
* **resolver:** probe unsettled threads before verdicts ([23f2808](https://github.com/crespocarlos/el-capitan/commit/23f2808e903578075e622d7b8b2d709b48070db1))
* **resolver:** refute every verdict before reporting it ([4bfe265](https://github.com/crespocarlos/el-capitan/commit/4bfe265a5ed75710cf4b8656ba6959c98ed6202f))
* **review:** collapse deleted files in review packages ([#157](https://github.com/crespocarlos/el-capitan/issues/157)) ([5286f2f](https://github.com/crespocarlos/el-capitan/commit/5286f2fd8fbe542ea027dbde02397c64aac024b4))
* **review:** count the orchestrator in a review's cost ([#185](https://github.com/crespocarlos/el-capitan/issues/185)) ([7c5d5f3](https://github.com/crespocarlos/el-capitan/commit/7c5d5f34c7b447f3f3787e55c07a29b5da5b8061))
* **review:** default to strict, require kind, and measure precision ([9fceca0](https://github.com/crespocarlos/el-capitan/commit/9fceca0537ab14670a29f7cfa5d59fa05636519f))
* **review:** enrich consolidated review output ([#163](https://github.com/crespocarlos/el-capitan/issues/163)) ([2dcea2f](https://github.com/crespocarlos/el-capitan/commit/2dcea2f434b05bce5251d323a28d601896944465))
* **review:** identify a review directory and document its paths contract ([f54f381](https://github.com/crespocarlos/el-capitan/commit/f54f381494fb8ab5285e01132df7a61930e9a81d))
* **review:** make the general reviewer the default code lens ([#179](https://github.com/crespocarlos/el-capitan/issues/179)) ([92fb3c6](https://github.com/crespocarlos/el-capitan/commit/92fb3c6461e43ffac96f22d570775a549a564105))
* **review:** name each lens for its own lane ([#195](https://github.com/crespocarlos/el-capitan/issues/195)) ([41d3139](https://github.com/crespocarlos/el-capitan/commit/41d313938ac871618a6112814b1e4740a632f38f))
* **review:** one-lens light tier for small changes made with no task ([dfad7cf](https://github.com/crespocarlos/el-capitan/commit/dfad7cf80ac42f521e6dacb342af58a01fbd9adc))
* **review:** one-lens light tier for small changes made with no task ([23c4641](https://github.com/crespocarlos/el-capitan/commit/23c4641d9aff99f1f6f8b88522973181019a0e16))
* **review:** one-lens light tier for small changes made with no task ([7ab5d19](https://github.com/crespocarlos/el-capitan/commit/7ab5d19b6a8e3ff9fb03166c36934f9720f44356))
* **review:** per-finding confidence with an evidence-gated raise ([81ca229](https://github.com/crespocarlos/el-capitan/commit/81ca229f3ef08054098e99d497106db9b39f6834))
* **review:** personas rewritten as attacks, architecture as a principal engineer (hardening phase 3, part 2) ([d9872ef](https://github.com/crespocarlos/el-capitan/commit/d9872ef8ab43f79838210991dde92b2f7516153e))
* **review:** personas rewritten as attacks, architecture as a principal engineer (hardening phase 3, part 2) ([7feddff](https://github.com/crespocarlos/el-capitan/commit/7feddffe1031e02e8f6e10b0be8cbaf8a8b3edee))
* **review:** record several finding outcomes in one call ([#189](https://github.com/crespocarlos/el-capitan/issues/189)) ([6a80d6c](https://github.com/crespocarlos/el-capitan/commit/6a80d6c49d0fdbbdc35930acefa8b272af7812d1))
* **review:** record what each review agent costs and calls ([#183](https://github.com/crespocarlos/el-capitan/issues/183)) ([0218d28](https://github.com/crespocarlos/el-capitan/commit/0218d286fe8b4a56521cd284a5473683589399bb))
* **review:** require comment bodies and readonly agents ([4ed669c](https://github.com/crespocarlos/el-capitan/commit/4ed669c74705bd378ed9f5aaaf3de4ad95e3b377))
* reviewrs imporovements ([bad94d2](https://github.com/crespocarlos/el-capitan/commit/bad94d288d4be0d2eda639ca423d19520364d35d))
* reviewrs imporovements ([5b7c208](https://github.com/crespocarlos/el-capitan/commit/5b7c20890f193998724528b6430ff976b96dbccb))
* **review:** stop sending reviewers what they already have ([#194](https://github.com/crespocarlos/el-capitan/issues/194)) ([cabdd67](https://github.com/crespocarlos/el-capitan/commit/cabdd67ab2f187b5695f9538780288d04cf53fa4))
* **ship:** a no-task crew open pr ships only what a finished review saw ([#149](https://github.com/crespocarlos/el-capitan/issues/149)) ([e24262e](https://github.com/crespocarlos/el-capitan/commit/e24262e6506dd27214fe2a48a16b016c7f79ffd5))
* **skills:** default to semantic commits and a PR body fallback ([#209](https://github.com/crespocarlos/el-capitan/issues/209)) ([0016271](https://github.com/crespocarlos/el-capitan/commit/00162718c9acfb2921e2f3d5fbeb4dbb6969ef43))
* sourcerer ([ee096d6](https://github.com/crespocarlos/el-capitan/commit/ee096d6aaff217a5345d57eec87a51d7ee8a7472))
* **spec:** offer design options and a skeleton checkpoint ([#203](https://github.com/crespocarlos/el-capitan/issues/203)) ([8cebf1f](https://github.com/crespocarlos/el-capitan/commit/8cebf1f3fa421e763e192efaf156a0c43e41eedf))
* task list ([86262ec](https://github.com/crespocarlos/el-capitan/commit/86262ec4ee76c024ed94dd9e6998b246b9535b15))
* task list ([3accf17](https://github.com/crespocarlos/el-capitan/commit/3accf171bf3a7bbffad7e01a2776c413b29be709))
* **task:** reconcile spec checkboxes from evidence ([#168](https://github.com/crespocarlos/el-capitan/issues/168)) ([9ef21a5](https://github.com/crespocarlos/el-capitan/commit/9ef21a58fbfb0ef5f83906353560b76707da6fce))
* the owner's PR review loop closes in one step: commit, push, answer threads, post the findings summary ([bdaf461](https://github.com/crespocarlos/el-capitan/commit/bdaf46158788269bf1cabb7e0746a4797ebfd0a3))
* the owner's PR review loop closes in one step: commit, push, answer threads, post the findings summary ([32f92ff](https://github.com/crespocarlos/el-capitan/commit/32f92ff1eef1c32d2105d22e06174d139b67fb07))
* the owner's PR review loop closes in one step: commit, push, answer threads, post the findings summary ([dec8d58](https://github.com/crespocarlos/el-capitan/commit/dec8d5892d0325d05c70f2a5eb1e3f2c9ce90a11))
* **tools:** agents call tools everywhere; skills used natively (Phase 5c) ([510fe85](https://github.com/crespocarlos/el-capitan/commit/510fe857135ea57902e6095dc5a89e4a9088d6a1))
* **tools:** agents call tools everywhere; skills used natively (Phase 5c) ([a0656f8](https://github.com/crespocarlos/el-capitan/commit/a0656f8a517f4ca448a601ab02137bbe5898025b))
* **tools:** agents call tools everywhere; skills used natively (Phase 5c) ([7009db5](https://github.com/crespocarlos/el-capitan/commit/7009db519d710ca8d611a71ec092fa6fe649db56))
* **tools:** cap a PR diff read and narrow it by path ([#190](https://github.com/crespocarlos/el-capitan/issues/190)) ([199efe3](https://github.com/crespocarlos/el-capitan/commit/199efe333814b0dd9969bde1d333f67eedc94653))
* **tools:** MCP servers, the review in code, structured replies (Phase 5b) ([2530b16](https://github.com/crespocarlos/el-capitan/commit/2530b1629826cb23e65cddc3d07ec20c0e739148))
* **tools:** MCP servers, the review in code, structured replies (Phase 5b) ([d0c7abe](https://github.com/crespocarlos/el-capitan/commit/d0c7abefd83ff2c85ba531ea3845aa6818211465))
* **tools:** one agent surface over typed core functions; shfmt from uv (Phase 5a) ([7686065](https://github.com/crespocarlos/el-capitan/commit/7686065ea2b52327ead93d4c0fd42c2b4529dec3))
* **tools:** one agent surface over typed core functions; shfmt from uv (Phase 5a) ([588f271](https://github.com/crespocarlos/el-capitan/commit/588f2713d6817376d0a7ee86da2abde29535fee7))
* **tools:** one agent surface over typed core functions; shfmt from uv (Phase 5a) ([b8e51be](https://github.com/crespocarlos/el-capitan/commit/b8e51be9cf6cad3fadcc11c66e392fd64c1aa1d9))
* **tools:** tools for reviewers' context and the remaining tool gaps ([#191](https://github.com/crespocarlos/el-capitan/issues/191)) ([6d90b16](https://github.com/crespocarlos/el-capitan/commit/6d90b16226498e6412d85a078cf2b219ae747881))
* **tui:** change a task's status with s, through crew-task.py after a confirm ([0b903f4](https://github.com/crespocarlos/el-capitan/commit/0b903f4677b43ba24fa060f1f9b35eff658bdd39))
* **tui:** change a task's status with s, through crew-task.py after a confirm ([12d521b](https://github.com/crespocarlos/el-capitan/commit/12d521b16cf6f3b9b5e65d913cda248959a2c022))
* **tui:** close any stale task as done ([f1d2193](https://github.com/crespocarlos/el-capitan/commit/f1d2193e8ff8b4a0574f7be83d9c95f22d0dd7a3))
* **tui:** close any stale task as done ([f9542fb](https://github.com/crespocarlos/el-capitan/commit/f9542fb909c41063a802e1a6d32208ca293b47dc))
* **tui:** one progress unit with bars, multi-branch phases, click and tab navigation ([d8fce64](https://github.com/crespocarlos/el-capitan/commit/d8fce6468f4c72e028bfa5d957900c4f63ec1f25))
* **tui:** one progress unit with bars, multi-branch phases, click and tab navigation ([3f87a1a](https://github.com/crespocarlos/el-capitan/commit/3f87a1a605bfcd884b0181ec8f219a4fc11eb13e))
* **tui:** Ongoing with phases, Tasks·PRs·Issues summary, Runs, automatic landed (Phase 7b) ([52d738a](https://github.com/crespocarlos/el-capitan/commit/52d738a1e39b7b6b0f28a47842457a1e37028690))
* **tui:** Ongoing with phases, Tasks·PRs·Issues summary, Runs, automatic landed (Phase 7b) ([0acb9cf](https://github.com/crespocarlos/el-capitan/commit/0acb9cfc1966c40d2640a3faf8b238f22581cebd))
* **tui:** read-only Textual dashboard over the crew ls and report data ([d5cd94f](https://github.com/crespocarlos/el-capitan/commit/d5cd94fe371037c61cf5d1c3a31b16d57b90ba6a))
* **tui:** read-only Textual dashboard over the crew ls and report data ([afff608](https://github.com/crespocarlos/el-capitan/commit/afff60875f4f9f8f1eb1b070a2147b643dad8185))
* **tui:** tokens per task, the total, and what running agents are using ([26f26ad](https://github.com/crespocarlos/el-capitan/commit/26f26adcfad6d0699cb21abcdef4475871fcdbf8))
* **tui:** tokens per task, the total, and what running agents are using ([006a14d](https://github.com/crespocarlos/el-capitan/commit/006a14dd09c7841fc7ffd23453c23f117ccf7bee))
* **tui:** true step progress in Runs; each resolve ends its own run ([4d3172c](https://github.com/crespocarlos/el-capitan/commit/4d3172c3a11a9a1b7d7b29b9ab9dc70d837d2dbb))
* **tui:** true step progress in Runs; each resolve ends its own run ([5988894](https://github.com/crespocarlos/el-capitan/commit/59888946fe9528baebb0b004b105daac81787133))
* verify PR review findings at the head, gate lookups, add tool hints ([#212](https://github.com/crespocarlos/el-capitan/issues/212)) ([ac3e62c](https://github.com/crespocarlos/el-capitan/commit/ac3e62c33a02ad5e0207d2879aba0ba9bc3a75da))
* **verify:** add fast and build tiers with changed-path scoping ([#166](https://github.com/crespocarlos/el-capitan/issues/166)) ([fe4b03f](https://github.com/crespocarlos/el-capitan/commit/fe4b03f0925b27a5ee15d9319590799c4f9583b8))


### Fixed

* a PR review's reply is the tool's, its lenses fit the change, it finds the checkout and reads past the changed files ([2786450](https://github.com/crespocarlos/el-capitan/commit/27864507f84729ea65f60cc75c48d14b46bc305f))
* a PR review's reply is the tool's, its lenses fit the change, it finds the checkout and reads past the changed files ([0b2bae3](https://github.com/crespocarlos/el-capitan/commit/0b2bae3e18f610c5f206ff9b90d2c92755f818be))
* a PR review's reply is the tool's, its lenses fit the change, it finds the checkout and reads past the changed files ([1fef1f2](https://github.com/crespocarlos/el-capitan/commit/1fef1f2c210cdace29015c9dde634bf82925132e))
* agents ([b937c0e](https://github.com/crespocarlos/el-capitan/commit/b937c0e2e52cd2a0db0158d21559e06917fdf205))
* **capture:** a hook heartbeat tells a dead reply capture from a slow review ([a53f5c6](https://github.com/crespocarlos/el-capitan/commit/a53f5c6214155120e3d83d8dd735c36e455113c0))
* **capture:** a hook heartbeat tells a dead reply capture from a slow review ([6312811](https://github.com/crespocarlos/el-capitan/commit/6312811cf15a5086e072c016781d40e95a75c136))
* **capture:** a hook heartbeat tells a dead reply capture from a slow review ([d83439c](https://github.com/crespocarlos/el-capitan/commit/d83439c795d1d813eda41bfb7b2f78a1e462c4a3))
* **capture:** find Cursor subagent transcripts by the parent conversation id ([7a1d9b6](https://github.com/crespocarlos/el-capitan/commit/7a1d9b6c418a5ff8968289bafa74fb2ca108e194))
* **capture:** find Cursor subagent transcripts by the parent conversation id ([9bde58b](https://github.com/crespocarlos/el-capitan/commit/9bde58b10a8e25e5de10111edb54bf8cb7aff771))
* **capture:** find the Cursor subagent transcript, save once, ask once for an unanswered reply ([ba16fbc](https://github.com/crespocarlos/el-capitan/commit/ba16fbc15b3658f04d17560a3c247739c4321e40))
* **capture:** find the Cursor subagent transcript, save once, ask once for an unanswered reply ([8bb2200](https://github.com/crespocarlos/el-capitan/commit/8bb22001b3756b1e91524c55aa0a8e275e411665))
* **ci:** drop an unused variable shellcheck reports in sync-skills ([cea3006](https://github.com/crespocarlos/el-capitan/commit/cea300678b7d927b0550cc9c1bd3ebe7e4922e73))
* **ci:** make validate pass on Linux; run reviewer evals on demand ([d5f8f33](https://github.com/crespocarlos/el-capitan/commit/d5f8f33952876dddfb745d18b28033672f65c9f4))
* **ci:** make validate pass on Linux; run reviewer evals on demand ([1ea4f54](https://github.com/crespocarlos/el-capitan/commit/1ea4f54ac2d26a0622157e4e640dde89f047a4c9))
* **ci:** pass an explicit remote and branch to the resolver JSON smoke ([3126e91](https://github.com/crespocarlos/el-capitan/commit/3126e91a8d37cc70139d03b8b6e3935a242f9cb2))
* **ci:** put uv's interpreter on PATH ([2b8e8ef](https://github.com/crespocarlos/el-capitan/commit/2b8e8ef8049d57abbc09c683be8d8fd641415316))
* **ci:** Python from uv on every leg; the lock-age check no longer depends on suite speed ([c9ff950](https://github.com/crespocarlos/el-capitan/commit/c9ff950cb9c5d1087c1b42f413f020ed9fa4a33a))
* claude ([ab5e7e3](https://github.com/crespocarlos/el-capitan/commit/ab5e7e390a16617a3679875c1e6ef1fb4cde02b2))
* claude ([01ea863](https://github.com/crespocarlos/el-capitan/commit/01ea863acfd37efba3a979262e4f869eaf797e6c))
* cr ([417d5b1](https://github.com/crespocarlos/el-capitan/commit/417d5b1fe6c4fef31ac9a465fd50e0e6991290ab))
* create issue skill ([821c06c](https://github.com/crespocarlos/el-capitan/commit/821c06c2629d1b5290ce10571e67c62ebbe05ea8))
* **crew:** close guard bypasses and harden install, verify, resolver ([a1ad1e5](https://github.com/crespocarlos/el-capitan/commit/a1ad1e5802c1f21316db5d328e18e720456ccd29))
* **crew:** close guard bypasses and harden install, verify, resolver ([f1f0e08](https://github.com/crespocarlos/el-capitan/commit/f1f0e0825a9ba9498c36186220ffcc907323cf45))
* **crew:** layer map always dispatched, review fixes via implement, bounded backups ([fef0caa](https://github.com/crespocarlos/el-capitan/commit/fef0caa02b600c4c8bab0dca2712d9c6e51f0d8b))
* **crew:** layer map always dispatched, review fixes via implement, bounded backups ([44774f3](https://github.com/crespocarlos/el-capitan/commit/44774f33a2a3e97d797ad8b77bc44af10c6516cf))
* **crew:** record-pr finds the task that already holds the PR, and runs the DONE gate from its checkout ([2648eab](https://github.com/crespocarlos/el-capitan/commit/2648eab3fb27bc988c428bc91cf6dc6190f9d6ca))
* **crew:** record-pr finds the task that already holds the PR, and runs the DONE gate from its checkout ([9617448](https://github.com/crespocarlos/el-capitan/commit/9617448e6cf3958f136a92dc19449ca847d0a58e))
* **crew:** status integrity, shell tripwire for task files, Cursor guards fail closed (hardening phase 5) ([1462388](https://github.com/crespocarlos/el-capitan/commit/146238853ac6c0e016626b401fc3f103af038e83))
* **crew:** status integrity, shell tripwire for task files, Cursor guards fail closed (hardening phase 5) ([2ca066d](https://github.com/crespocarlos/el-capitan/commit/2ca066d0bdefed1266547968fc837a8adf119b66))
* **crew:** subagents need no hand-holding (hardening phase 1) ([7932ca3](https://github.com/crespocarlos/el-capitan/commit/7932ca3159994897f5893d0527640b37cc75b28c))
* **crew:** subagents need no hand-holding (hardening phase 1) ([5d961c8](https://github.com/crespocarlos/el-capitan/commit/5d961c816a5537fdd73c197927cc0b03ff4f31a7))
* **cursor:** hooks through dotfiles links, honest fallback warning, one lookup skill ([3a8dab5](https://github.com/crespocarlos/el-capitan/commit/3a8dab5bc15ae14f2e1c2b21bea10c5af9d56c7d))
* **cursor:** hooks through dotfiles links, honest fallback warning, one lookup skill ([29211d7](https://github.com/crespocarlos/el-capitan/commit/29211d72fc26cc3499a3ef481ec57434fd3d5c4e))
* **cursor:** ship in user-level files, without the local plugin ([94ec6be](https://github.com/crespocarlos/el-capitan/commit/94ec6beea3b4300b542b1c19a03543510dd215a7))
* **cursor:** ship in user-level files, without the local plugin ([6c7a95f](https://github.com/crespocarlos/el-capitan/commit/6c7a95f6be830605460df94a23bf3c9290ad9a6e))
* **evals:** four reviewer-eval cases credit the catches their personas made ([e92a213](https://github.com/crespocarlos/el-capitan/commit/e92a2133ef34d98f4e533f8f48c3b84e23e48db0))
* **evals:** four reviewer-eval cases credit the catches their personas made ([bdfb422](https://github.com/crespocarlos/el-capitan/commit/bdfb422196f866e65f22b3aa4447459f19f337d8))
* **evals:** score reviewer replies recorded before the crew-reply block ([7f64957](https://github.com/crespocarlos/el-capitan/commit/7f64957e3da9129bfed68b76d0e85e75c73eb624))
* **evals:** score reviewer replies recorded before the crew-reply block ([653640f](https://github.com/crespocarlos/el-capitan/commit/653640f793a921245d01778fd4b6b33417d3dcb2))
* fllow up fixes ([5adbec9](https://github.com/crespocarlos/el-capitan/commit/5adbec930782320b447ce29695129ddb28633925))
* gates ([89c67d3](https://github.com/crespocarlos/el-capitan/commit/89c67d3c5a490ca25b10657893118c888e2a88aa))
* guard task specs against cross-task overwrite ([7d4dba7](https://github.com/crespocarlos/el-capitan/commit/7d4dba77ff5fdf4c0167ce1780ab7d8e0640d52b))
* **guard:** a push scans only what it publishes; a commit's failed git read names its cause ([14dc15d](https://github.com/crespocarlos/el-capitan/commit/14dc15d274f1e03b2df15f6bd8d80a9383cc1fd2))
* **guard:** a push scans only what it publishes; a commit's failed git read names its cause ([4eb5945](https://github.com/crespocarlos/el-capitan/commit/4eb59458b952e63277f248beb59bcc71f58d8a58))
* **guard:** edits go through the Edit tool, in every harness (T4.5) ([b3cf47c](https://github.com/crespocarlos/el-capitan/commit/b3cf47c2651eef6f18e9b5f62b10680acb0505ed))
* **guard:** edits go through the Edit tool, in every harness (T4.5) ([001202f](https://github.com/crespocarlos/el-capitan/commit/001202f2fcf4572b634360dfd25b300126e8d3eb))
* **guard:** spec edits without a prompt; the status rule holds Status moves in every harness ([39f43a8](https://github.com/crespocarlos/el-capitan/commit/39f43a8fec3c353d23f36ee427fd29fa6b75699d))
* **guard:** spec edits without a prompt; the status rule holds Status moves in every harness ([54c6c0d](https://github.com/crespocarlos/el-capitan/commit/54c6c0dd6593c028b7203f6a013b91de398c3c01))
* hardcodes ([90248f7](https://github.com/crespocarlos/el-capitan/commit/90248f7cf7c27c83d345dd0d6c1a459abfa87d3e))
* **hooks:** allow only the pipeline scratch dir, and correct the zsh fixtures ([d9b87ec](https://github.com/crespocarlos/el-capitan/commit/d9b87ec19fb8fc3d3c070ca3730fc482fb9db333))
* **hooks:** each hook runs once per harness (Cursor speed phase A) ([ecf6332](https://github.com/crespocarlos/el-capitan/commit/ecf6332d6e03d26ed6af082aa6ae0321ceaab3fe))
* **hooks:** each hook runs once per harness (Cursor speed phase A) ([5db5955](https://github.com/crespocarlos/el-capitan/commit/5db5955a1ec8b5d9cc549127348b307dca330a22))
* **hooks:** make the zsh-expansion guard fire without a declaration ([172acd0](https://github.com/crespocarlos/el-capitan/commit/172acd0452755d66a3cfc5b00a6639eb941316f2))
* **hooks:** quiet idle notifications; task files writable without prompts, Status guarded ([534f5b8](https://github.com/crespocarlos/el-capitan/commit/534f5b8edc0a77632bd75c83a8c236912370a0cd))
* **hooks:** quiet idle notifications; task files writable without prompts, Status guarded ([c22bb75](https://github.com/crespocarlos/el-capitan/commit/c22bb75ce13c15c9aa4a1d05eaa983a0de812950))
* **hooks:** scope the PR-review read guard to the PR review's own personas ([8cd0351](https://github.com/crespocarlos/el-capitan/commit/8cd03519cd2f49b7e7ba6ad157e478423aed4531))
* **hooks:** scope the PR-review read guard to the PR review's own personas ([4ca4297](https://github.com/crespocarlos/el-capitan/commit/4ca429735d1b37bd64ace6f916823c41a7df4080))
* **hooks:** shell guard allows read-only Python heredocs, catches paths inside command strings ([#148](https://github.com/crespocarlos/el-capitan/issues/148)) ([bbc2a3d](https://github.com/crespocarlos/el-capitan/commit/bbc2a3d17ecf7e7a6132d8e885f20fdd98c2922e))
* **hooks:** stop denying a backslash inside a quoted gh argument ([4c3d86c](https://github.com/crespocarlos/el-capitan/commit/4c3d86cb4c2e1a7a17d7c312479a5ee4cb72897c))
* **implement:** atomic notes refuse early, criteria owned in code, batch gate reads its batch ([b1bb828](https://github.com/crespocarlos/el-capitan/commit/b1bb828e41f6135c529d2226c940dac0e7dae4e1))
* **implement:** atomic notes refuse early, criteria owned in code, batch gate reads its batch ([f1d1519](https://github.com/crespocarlos/el-capitan/commit/f1d15190a57c5e0d6478ad7f1cadc86868ecea7c))
* **implement:** scope by task id; plain requests run one task and hand off truthfully ([1b7b180](https://github.com/crespocarlos/el-capitan/commit/1b7b180f28e5ebf72c63445b20f3ecff1af5b107))
* **implement:** scope by task id; plain requests run one task and hand off truthfully ([bf35fff](https://github.com/crespocarlos/el-capitan/commit/bf35fff059bc595d2b4ca5e0805e31ea7e58f515))
* **install:** never break ~/.codex/config.toml; write Codex's own table form and validate before writing ([cb1b1ff](https://github.com/crespocarlos/el-capitan/commit/cb1b1ff29da5ecfa639cacc7dc04aebd1fa3030f))
* **install:** never break ~/.codex/config.toml; write Codex's own table form and validate before writing ([9e97f04](https://github.com/crespocarlos/el-capitan/commit/9e97f04d6fe3eed678039475a910a50bcd2c9ae0))
* **install:** prune only install's own epoch backups, ordered by epoch ([1a8e0a5](https://github.com/crespocarlos/el-capitan/commit/1a8e0a5d47aa8ab1989082decc6209b3f4317988))
* **install:** prune only install's own epoch backups, ordered by epoch ([bfff149](https://github.com/crespocarlos/el-capitan/commit/bfff1491dad2ba18a6056648329842bb9a41beab))
* **install:** register the crew MCP servers in every Claude config dir ([a36616f](https://github.com/crespocarlos/el-capitan/commit/a36616fdc482f0ff4488a12e822bb64679de6fca))
* **install:** register the crew MCP servers in every Claude config dir ([7d60328](https://github.com/crespocarlos/el-capitan/commit/7d60328f22062ded2810485ef9da22b85aeda0d7))
* **install:** register the crew servers for CLAUDE_CONFIG_DIR=~/.claude ([270545c](https://github.com/crespocarlos/el-capitan/commit/270545cdd3743389daee22d18d04333dd5629d6d))
* **lint:** keep the git-fact rule comment within the block limit ([340ddad](https://github.com/crespocarlos/el-capitan/commit/340ddadee5fe827c799bfc6c7925474baf71d373))
* memory ([9ec8089](https://github.com/crespocarlos/el-capitan/commit/9ec8089f07900693e598fd8ebe15393d05869fc3))
* memory ([8187fbe](https://github.com/crespocarlos/el-capitan/commit/8187fbe56ff793e2a532f26f987811d77401741a))
* memory stored issues ([e5b2eac](https://github.com/crespocarlos/el-capitan/commit/e5b2eac954227da2fa05a973aa6b5db748c94bc3))
* **memory:** a MEMORY.md heading and an entry naming its own repo are not review cases ([879e64a](https://github.com/crespocarlos/el-capitan/commit/879e64adc717ae26105c989f49f23ca9c1d8f0e5))
* **memory:** a MEMORY.md heading and an entry naming its own repo are not review cases ([09e92ee](https://github.com/crespocarlos/el-capitan/commit/09e92ee1998d7fd546ca69a34ddbbd925ba1d01f))
* **memory:** let the capture ask-log drain so it cannot report phantom work ([d29dcee](https://github.com/crespocarlos/el-capitan/commit/d29dcee8377252cbb89888302e3cf2a0630dbce0))
* **memory:** queue capture reviews so a subagent cannot ask into the void ([8e4e7b8](https://github.com/crespocarlos/el-capitan/commit/8e4e7b82c2693700eeb007ef26cf396137c8957b))
* **memory:** the capture prompt drafts through crew_mem_write; a bad draft names its remedy ([8771b88](https://github.com/crespocarlos/el-capitan/commit/8771b887206849ea1d02cafd7e517776baea9697))
* **memory:** the capture prompt drafts through crew_mem_write; a bad draft names its remedy ([b104de5](https://github.com/crespocarlos/el-capitan/commit/b104de5c45a998f54aff642b5a40a58f7bea7278))
* more fixes ([8c7da20](https://github.com/crespocarlos/el-capitan/commit/8c7da20bc5839db5f84d699aeb17d23cf0b1d5eb))
* **permissions:** drop rules that skip the command check ([614753b](https://github.com/crespocarlos/el-capitan/commit/614753b4a359d74d6f5b0cb46a5b8cbeec8f6ec3))
* **permissions:** nothing that pushes is pre-approved; crew-ops verbs carry a routine or gated tier ([d2d6511](https://github.com/crespocarlos/el-capitan/commit/d2d6511f4685765b6841e7b423afe14a379d4f80))
* **permissions:** nothing that pushes is pre-approved; crew-ops verbs carry a routine or gated tier ([aea68a8](https://github.com/crespocarlos/el-capitan/commit/aea68a8807fc2b2df5b66f44365aa20ef500feab))
* **permissions:** reconcile permission rules at install so they cannot drift ([f1752b2](https://github.com/crespocarlos/el-capitan/commit/f1752b209f44d88302a88600edc305abc453546b))
* **permissions:** scope the task-dir ask rule to SPEC.md ([b8f4a8b](https://github.com/crespocarlos/el-capitan/commit/b8f4a8b3f5c826944231033cac3275628d405240))
* **permissions:** stop an allow rule shadowing the ask rule ([076609e](https://github.com/crespocarlos/el-capitan/commit/076609eeb61e70434318569152095e5a8847c8c7))
* personas ([b4a6087](https://github.com/crespocarlos/el-capitan/commit/b4a6087c17c93459e335e022fdb2aeb4e6a43f8b))
* personas ([734f020](https://github.com/crespocarlos/el-capitan/commit/734f020fbce46e14bb68afc07f5b232bacc71833))
* Phase 1 hotfixes from the 360 analysis ([90b9b08](https://github.com/crespocarlos/el-capitan/commit/90b9b081a4d118c87e64ed5e55de4fb41fbf51a7))
* Phase 1 hotfixes from the 360 analysis ([7527cd4](https://github.com/crespocarlos/el-capitan/commit/7527cd49f12373b7bd1eeb991c629250666f4a73))
* **pipeline:** close silent-failure holes in guards and state ([33be7fc](https://github.com/crespocarlos/el-capitan/commit/33be7fc99c145ccbdb207f942122112b22f0ab21))
* Python 3.12 compatibility, tested in CI ([feb226b](https://github.com/crespocarlos/el-capitan/commit/feb226b37136890e3f93767904e8bfa3429a3d60))
* Python 3.12 compatibility, tested in CI ([2257e91](https://github.com/crespocarlos/el-capitan/commit/2257e91416c14424353a3eafd280ac438757ea7a))
* **repo:** keep per-run agent state out of version control ([9129018](https://github.com/crespocarlos/el-capitan/commit/91290185d06a10aea6f1bd895b7cb4479803ab55))
* resolve ([2736123](https://github.com/crespocarlos/el-capitan/commit/27361232ce72d0d019dd9a0761fe20fd22ef77c9))
* resolve ([9a6e7cd](https://github.com/crespocarlos/el-capitan/commit/9a6e7cdeb24fc10ace0f04566d2ffbe59258bb3b))
* **resolver:** evaluate bot threads equally and always publish the report ([a771bba](https://github.com/crespocarlos/el-capitan/commit/a771bbac13cff86e3043a85297dc43f6791cf64d))
* review ([79e286d](https://github.com/crespocarlos/el-capitan/commit/79e286d3825f381e181722237d7de588943d8c34))
* review ([ab533ef](https://github.com/crespocarlos/el-capitan/commit/ab533ef10a02b81ff1e3fa8b17074c5014f1c688))
* review anchors cite the file's line, never the package's ([d7fed1c](https://github.com/crespocarlos/el-capitan/commit/d7fed1c2e030342824a26925deba0a0e9fe17008))
* review anchors cite the file's line, never the package's ([0abfe1b](https://github.com/crespocarlos/el-capitan/commit/0abfe1b75fe9e07dbfb49e18075be3b496f2304d))
* review commit* ([811926f](https://github.com/crespocarlos/el-capitan/commit/811926f79dcbd45c588cff4f13539a15bf38b8ec))
* **review,memory:** sandbox-safe review dir and usable inbox ids ([e8afe6f](https://github.com/crespocarlos/el-capitan/commit/e8afe6f001d9a0d6018116ddf1e34121a899779c))
* **review:** anchor the address window and flag undrafted rejections ([#198](https://github.com/crespocarlos/el-capitan/issues/198)) ([6345385](https://github.com/crespocarlos/el-capitan/commit/63453853c6398fdbe86de6db266b26fbe3849c39))
* **review:** author comments, gate strictly, and keep both lenses' evidence ([09dbdbe](https://github.com/crespocarlos/el-capitan/commit/09dbdbe2074716669349b92d110869361e672f10))
* **review:** consolidation groups findings that share a claim, not just a line ([335baee](https://github.com/crespocarlos/el-capitan/commit/335baeea3d9a6fb1e092e170cad35693b13263fc))
* **review:** consolidation groups findings that share a claim, not just a line ([8d853f2](https://github.com/crespocarlos/el-capitan/commit/8d853f253424fff56acab234e7c334091e1649df))
* **review:** count a tool call once per id when measuring a run ([#200](https://github.com/crespocarlos/el-capitan/issues/200)) ([2a1507a](https://github.com/crespocarlos/el-capitan/commit/2a1507ab04091b19398b153b399caac3b4879c8c))
* **review:** dispatch takes the lens questions as arguments ([aa31356](https://github.com/crespocarlos/el-capitan/commit/aa313561e5865b93e40256b0a6a62ba30eafd819))
* **review:** dispatch takes the lens questions as arguments ([7934c63](https://github.com/crespocarlos/el-capitan/commit/7934c63b622435da9b60ff0ed189144a685e692e))
* **review:** dispatch takes the lens questions as arguments ([b3ce39f](https://github.com/crespocarlos/el-capitan/commit/b3ce39fbd63fd50f9c0cc56d41d2f237200892ce))
* **review:** give the address summary a memory and not-drafted line ([#199](https://github.com/crespocarlos/el-capitan/issues/199)) ([2c667c3](https://github.com/crespocarlos/el-capitan/commit/2c667c3e81b97399d57b39efcc4bb1f09a3b9037))
* **review:** hold the verdict at the lenses' assessment; one excerpt contract ([c292374](https://github.com/crespocarlos/el-capitan/commit/c292374dfbf92522382329cae308cc30fbd7f3aa))
* **review:** hold the verdict at the lenses' assessment; one excerpt contract ([e94a6d7](https://github.com/crespocarlos/el-capitan/commit/e94a6d7c5484b375faccd26f75cb121717d62055))
* **review:** keep every finding — mend refused records, never cut adversarial ones, list what was not emitted, ship backstop ([658e189](https://github.com/crespocarlos/el-capitan/commit/658e1895cbc16b78fd12a79bd2ec7e9fc6bf2f85))
* **review:** keep every finding — mend refused records, never cut adversarial ones, list what was not emitted, ship backstop ([56eca6c](https://github.com/crespocarlos/el-capitan/commit/56eca6cf9cc6f779b6fc8043d329f8dad319fe21))
* **review:** keep the newest round's decisions in a PR review ([#201](https://github.com/crespocarlos/el-capitan/issues/201)) ([9ef65dc](https://github.com/crespocarlos/el-capitan/commit/9ef65dcf8048561740b4eabbe39dd3bba6575ba4))
* **review:** make prior outcomes checkable and re-checked ([#202](https://github.com/crespocarlos/el-capitan/issues/202)) ([ea65b76](https://github.com/crespocarlos/el-capitan/commit/ea65b76aa91c8bf496b651536a490414c3341efa))
* **review:** name each lens and label in the review-metrics answer ([#177](https://github.com/crespocarlos/el-capitan/issues/177)) ([07b4128](https://github.com/crespocarlos/el-capitan/commit/07b41287b4139c71081c234afeb704515f50fa42))
* **review:** PR-mode normalize leaves out --repo and --head ([c3e9909](https://github.com/crespocarlos/el-capitan/commit/c3e9909b7c6eb6bf7c4177778540bd7e6bbda443))
* **review:** PR-mode normalize leaves out --repo and --head ([e782a92](https://github.com/crespocarlos/el-capitan/commit/e782a92bbada1f2e9482b0996a1605739482cada))
* **review:** price the address step up to the owner's answer ([#197](https://github.com/crespocarlos/el-capitan/issues/197)) ([c5ea122](https://github.com/crespocarlos/el-capitan/commit/c5ea122929edaf4f5de2945d0bf3d193de1fff7c))
* reviewr ([69e97ea](https://github.com/crespocarlos/el-capitan/commit/69e97eaa02b069b2cca4a99ebb8c67a9068f3f74))
* reviewr ([7f3fd5e](https://github.com/crespocarlos/el-capitan/commit/7f3fd5e29496a4b707c4aee7629106a37da2d88b))
* reviewre cursor harness ([f272972](https://github.com/crespocarlos/el-capitan/commit/f272972cf4abd25e1a25d1bc8a18ac6b7f355426))
* **review:** refuse to finish an already finished review ([#186](https://github.com/crespocarlos/el-capitan/issues/186)) ([e2ea398](https://github.com/crespocarlos/el-capitan/commit/e2ea39843bdd76f9d9f61a8030ec2027733dbc2b))
* **review:** report every reply violation and carry it into the resume ([#154](https://github.com/crespocarlos/el-capitan/issues/154)) ([1dd186e](https://github.com/crespocarlos/el-capitan/commit/1dd186e269e6ed726d55e929520c05c62a97ebcb))
* **review:** save the reviewer-layers reply so the layer map reaches dispatch ([5242f39](https://github.com/crespocarlos/el-capitan/commit/5242f3928dbf316151c80566fb437dc89de84fd1))
* **review:** save the reviewer-layers reply so the layer map reaches dispatch ([ac072f5](https://github.com/crespocarlos/el-capitan/commit/ac072f50748ca37a156511293fd79a892db3a121))
* **review:** the review flow works live in Claude Code and Cursor ([23c6343](https://github.com/crespocarlos/el-capitan/commit/23c6343e9c28a4da2f1776f60287eb1f19b0f18a))
* **review:** the review flow works live in Claude Code and Cursor ([9e970e1](https://github.com/crespocarlos/el-capitan/commit/9e970e13eeede2e5a146bb0de62c77b3751ab573))
* **review:** the review flow works live in Claude Code and Cursor ([3793ce7](https://github.com/crespocarlos/el-capitan/commit/3793ce7598e800de5a07d0566cd98abb4613d013))
* **review:** tighten the address flow: one-call recording, safer close, one dispatch error, address cost ([#196](https://github.com/crespocarlos/el-capitan/issues/196)) ([5b3b526](https://github.com/crespocarlos/el-capitan/commit/5b3b526285ebc74d4412115df517409e553ec3f7))
* **rules:** always-on rules load once, through install's global block ([aefffb5](https://github.com/crespocarlos/el-capitan/commit/aefffb5aa73111ec0fee36ea1ed894bc48008a24))
* **rules:** always-on rules load once, through install's global block ([f7362e1](https://github.com/crespocarlos/el-capitan/commit/f7362e12e399b694a616f8cd287016c9b6e9b857))
* **ship:** check the review of the branch being shipped, not the task's newest review ([3a27292](https://github.com/crespocarlos/el-capitan/commit/3a272929f0f7480a05c4836145ab57133305ec2a))
* **ship:** check the review of the branch being shipped, not the task's newest review ([897fe1b](https://github.com/crespocarlos/el-capitan/commit/897fe1bead6c11eaeed73a367683c2499382c778))
* **ship:** keep task_ship.py within the module cap after merging main ([ede1927](https://github.com/crespocarlos/el-capitan/commit/ede1927b7d4c9d6d8bc9af0e4450b8102082d1a3))
* **ship:** open the PR without re-running tests, merge once, ship only the recorded tree; freeze spec tests at Gate 1 ([3dfec7b](https://github.com/crespocarlos/el-capitan/commit/3dfec7ba1274c6b3819d24f2f879cd7a728fbef9))
* **ship:** open the PR without re-running tests, merge once, ship only the recorded tree; freeze spec tests at Gate 1 ([57db30f](https://github.com/crespocarlos/el-capitan/commit/57db30f1825490c5364d2897271ee6bd43dc60af))
* **task:** support informational post-pr verification ([#167](https://github.com/crespocarlos/el-capitan/issues/167)) ([35bc79c](https://github.com/crespocarlos/el-capitan/commit/35bc79c27505dfdf3600b4b4ff0aba49e25d500c))
* **test:** pick the exported unit by name, not the first .md in global/ ([3725f99](https://github.com/crespocarlos/el-capitan/commit/3725f9987e34c49cf298df9bbbd5f6637bac5f08))
* **test:** pick the exported unit by name, not the first .md in global/ ([f7f4448](https://github.com/crespocarlos/el-capitan/commit/f7f4448551dd31da3887b57a83d806ad27752eda))
* **test:** the deep-pipeline bound allows a loaded CI runner ([f734b92](https://github.com/crespocarlos/el-capitan/commit/f734b92c746a20268a2ee8f95a2fd31fd652d202))
* **tools:** drop the unproven reviewer tools and fix recorded tool failures ([#192](https://github.com/crespocarlos/el-capitan/issues/192)) ([7ce460a](https://github.com/crespocarlos/el-capitan/commit/7ce460a7a0bbae2fb349b25c577c720f87365c37))
* **tools:** finish the large-PR fallback and correct the hints ([#193](https://github.com/crespocarlos/el-capitan/issues/193)) ([004d875](https://github.com/crespocarlos/el-capitan/commit/004d8758c04301ccfd9d77d60b417025d1790d2c))
* **tools:** refuse an argument a tool does not take ([#187](https://github.com/crespocarlos/el-capitan/issues/187)) ([60e1384](https://github.com/crespocarlos/el-capitan/commit/60e13844cd9ea2dfc9b82ad9c0a54807a391384e))
* **tools:** run git and gh in the call's root, never the server's cwd ([3b4d682](https://github.com/crespocarlos/el-capitan/commit/3b4d682790209400163242829e7c25bd4dd84302))
* **tools:** run git and gh in the call's root, never the server's cwd ([fd92f73](https://github.com/crespocarlos/el-capitan/commit/fd92f7334259aebabaf9e925c2654f950c5e5b1d))
* **tui:** hovered rows keep their column widths; PR and issue cells link on every tab ([b626bfe](https://github.com/crespocarlos/el-capitan/commit/b626bfe8ae1218b499e9b7fc558b4e131df49799))
* **tui:** hovered rows keep their column widths; PR and issue cells link on every tab ([bcc07d8](https://github.com/crespocarlos/el-capitan/commit/bcc07d8ac2ef89512583aa43675eb0ea0744b7cc))
* **tui:** keyed rows, workers, live tokens, one status dialog (Phase 7a) ([ef86ef9](https://github.com/crespocarlos/el-capitan/commit/ef86ef9d71e378dd10eed048b1aad1517b029571))
* **tui:** keyed rows, workers, live tokens, one status dialog (Phase 7a) ([5e56d07](https://github.com/crespocarlos/el-capitan/commit/5e56d0788295631dd1cf1d93fd345b613334a67d))
* **tui:** no draw while the app closes; draw the main screen under a dialog ([fe4af6b](https://github.com/crespocarlos/el-capitan/commit/fe4af6be4093e3de0156370e5465de476fbcd1e9))
* **tui:** no draw while the app closes; draw the main screen under a dialog ([78d6a22](https://github.com/crespocarlos/el-capitan/commit/78d6a22991c980c302ed5010dd35404665d1d4cc))
* **tui:** runs end, stages fold, reports and targets per run, views catch new PRs ([b73df6a](https://github.com/crespocarlos/el-capitan/commit/b73df6aa25e897b1a46084cc3a6e847c1c6f6f7b))
* **tui:** runs end, stages fold, reports and targets per run, views catch new PRs ([3190204](https://github.com/crespocarlos/el-capitan/commit/319020495c630a087632d42822c6831a6730e2d4))
* **tui:** runs end, stages fold, reports and targets per run, views catch new PRs ([3273ec6](https://github.com/crespocarlos/el-capitan/commit/3273ec680516b56345d302393d14c0ef686aedc9))
* **tui:** runs end, stages fold, reports and targets per run, views catch new PRs ([0c95613](https://github.com/crespocarlos/el-capitan/commit/0c95613f0f5ae5f7e4c98b5c979f95c1d9343765))
* **tui:** Runs shows the present; a run stops by what the TUI can see ([ffe543b](https://github.com/crespocarlos/el-capitan/commit/ffe543b6ceabd3fbbe453ab7ec6523c311edd6e3))
* **tui:** Runs shows the present; a run stops by what the TUI can see ([e129588](https://github.com/crespocarlos/el-capitan/commit/e1295889bda7f0cc660e604520dd374213ba5e96))
* **tui:** show a move's refusal, and offer close as done for a task with a PR ([a3c527b](https://github.com/crespocarlos/el-capitan/commit/a3c527b27eab29a346e1b764cf393f68fefee945))
* **tui:** show a move's refusal, and offer close as done for a task with a PR ([b0edd2c](https://github.com/crespocarlos/el-capitan/commit/b0edd2cf689ce938672f90712cf44cf2dff5e538))
* **verify:** spec tests stand in only when the repository declares no gates ([45c229b](https://github.com/crespocarlos/el-capitan/commit/45c229bddcc79ea361165be457e8187e3081cc7b))
* **verify:** spec tests stand in only when the repository declares no gates ([54c3f4b](https://github.com/crespocarlos/el-capitan/commit/54c3f4b21cbf924fd412b413f41da177eb2c6681))
* wall of text ([b6268d7](https://github.com/crespocarlos/el-capitan/commit/b6268d7b22cd841cebf8409cea064b13463af7e6))
* what the live matrix found: spec agents, review next steps, verify without CI, PR-mode read guard, memory scopes ([db59550](https://github.com/crespocarlos/el-capitan/commit/db595507601508bcc279b52762a6369160948474))
* what the live matrix found: spec agents, review next steps, verify without CI, PR-mode read guard, memory scopes ([7c86a65](https://github.com/crespocarlos/el-capitan/commit/7c86a65bcbceb23c331c407a0ea2836538f85efc))


### Changed

* **catalog:** tools.json lists commands only; TOOLS.md keeps what code cannot say ([8220e52](https://github.com/crespocarlos/el-capitan/commit/8220e52e851352fab98d57f30f7620f57f6a272c))
* **catalog:** tools.json lists commands only; TOOLS.md keeps what code cannot say ([6cdc519](https://github.com/crespocarlos/el-capitan/commit/6cdc519e82df689eae8c5720be35e6d513a0f69e))
* **catalog:** tools.json lists commands only; TOOLS.md keeps what code cannot say ([3af2ef1](https://github.com/crespocarlos/el-capitan/commit/3af2ef12b90aa9562d6f7ee846a4643fb85cdb44))
* constants-at-top lint — module constants above the first def, 79 moved ([11d618c](https://github.com/crespocarlos/el-capitan/commit/11d618ca54ebbcc2d7ca166cbcd9a1fcc3cce567))
* constants-at-top lint — module constants above the first def, 79 moved ([b6d9ae7](https://github.com/crespocarlos/el-capitan/commit/b6d9ae77b9cd77f6a0260369ae58696c7f3959b5))
* **core:** decouple runtime and pack boundaries ([#173](https://github.com/crespocarlos/el-capitan/issues/173)) ([47421a0](https://github.com/crespocarlos/el-capitan/commit/47421a014580887c28f26420c40a98a8cdee7c63))
* **core:** simplify agent workflow surface ([#172](https://github.com/crespocarlos/el-capitan/issues/172)) ([14cee19](https://github.com/crespocarlos/el-capitan/commit/14cee19f8bc9e321ad8f2c871b3135055c7eb7c3))
* **crew:** prompt headroom by moving text, module splits, growth rule (hardening phase 4) ([9f7565d](https://github.com/crespocarlos/el-capitan/commit/9f7565d06ecdd0ace355d981ca7b8fbd5e7ae4f3))
* **crew:** prompt headroom by moving text, module splits, growth rule (hardening phase 4) ([223686b](https://github.com/crespocarlos/el-capitan/commit/223686b627246410da566f46a2426bfd23011f8c))
* **crew:** remove generated README blocks ([#165](https://github.com/crespocarlos/el-capitan/issues/165)) ([8dc953d](https://github.com/crespocarlos/el-capitan/commit/8dc953d47d7d3b5cff18419344c8c8e2ff0c3fcc))
* enforce skill loading and route on plain requests ([#175](https://github.com/crespocarlos/el-capitan/issues/175)) ([e742508](https://github.com/crespocarlos/el-capitan/commit/e7425082681a8c92f7f8b5bb785d35c7f23256d8))
* **gh:** read PR facts through crew-pr-actions ([069e650](https://github.com/crespocarlos/el-capitan/commit/069e650028dbdebf18ab584f2e4ca100c5e7624c))
* harness config paths behind the adapters, one Claude config-dir reader ([4284fcc](https://github.com/crespocarlos/el-capitan/commit/4284fcc45b965df620decd412daee2bd14b8620a))
* harness config paths behind the adapters, one Claude config-dir reader ([4c5d585](https://github.com/crespocarlos/el-capitan/commit/4c5d5853202ec98d695221a502ffa9183cb434c4))
* harness-neutral sources (agents/, skills/, hooks/) and one installed home in ~/.agent ([b26a0ed](https://github.com/crespocarlos/el-capitan/commit/b26a0ed70644ee5b72eadc42a04d8fa379c31e17))
* harness-neutral sources (agents/, skills/, hooks/) and one installed home in ~/.agent ([0d68776](https://github.com/crespocarlos/el-capitan/commit/0d687766905c64e71f68bd87f17dd533b9e9c1ed))
* hooks diet, one dispatcher, gitleaks, narrowed permissions (Phase 3) ([3706a29](https://github.com/crespocarlos/el-capitan/commit/3706a292de9f1dad32e57ff0f2d97f5c05beba2a))
* hooks diet, one dispatcher, gitleaks, narrowed permissions (Phase 3) ([6c7da56](https://github.com/crespocarlos/el-capitan/commit/6c7da56399e1b126d0ecfc354b92e14a2cea2051))
* hooks diet, one dispatcher, gitleaks, narrowed permissions (Phase 3) ([ea62f75](https://github.com/crespocarlos/el-capitan/commit/ea62f75c62e7cc7ba2bc7cabed71c67b229d29a7))
* **hooks:** one contract, one rule per hook, fail open by default ([580b8bd](https://github.com/crespocarlos/el-capitan/commit/580b8bd0bd2d0a2aadda4c73c6dd9e4eb902f1d4))
* **implement:** one workflow controller, no detached verify ([#170](https://github.com/crespocarlos/el-capitan/issues/170)) ([1e4e6b9](https://github.com/crespocarlos/el-capitan/commit/1e4e6b90f2651a95f243e6a8f787740672365321))
* **markdown:** one CommonMark parser behind lib.markdown, one Section renderer, one-renderer lint ([9f44d08](https://github.com/crespocarlos/el-capitan/commit/9f44d087b47d390d4fce4b9808c84eef948634f7))
* **markdown:** one CommonMark parser behind lib.markdown, renderers own every gap and rule, one-renderer lint ([5daec31](https://github.com/crespocarlos/el-capitan/commit/5daec3179730cab767a584aa4928abceb7d1d629))
* **markdown:** one CommonMark parser behind lib.markdown, renderers own every gap and rule, one-renderer lint ([f0b4276](https://github.com/crespocarlos/el-capitan/commit/f0b42766a9478afbfdf2412f65bc1b239816d3a6))
* **markdown:** one CommonMark parser behind lib.markdown, renderers own every gap and rule, one-renderer lint ([173db51](https://github.com/crespocarlos/el-capitan/commit/173db5156e93e36161391468ae18224fa7783203))
* no magic values — PLR2004 named constants, one StrEnum per closed set, stored formats unchanged ([f60b52d](https://github.com/crespocarlos/el-capitan/commit/f60b52de73470b815fc7eeaaa0fa2fc73ab24881))
* no magic values — PLR2004 named constants, one StrEnum per closed set, stored formats unchanged ([2222721](https://github.com/crespocarlos/el-capitan/commit/2222721e38db32a312d3485938aa9c581f743b44))
* no module under 100 lines — 22 merges into their consumers, lib/github split, small-module lint ([8353b38](https://github.com/crespocarlos/el-capitan/commit/8353b3848fe6a15b635c3b4d1d833d4edb101a1c))
* no module under 100 lines — 22 merges into their consumers, lib/github split, small-module lint ([4c5ed35](https://github.com/crespocarlos/el-capitan/commit/4c5ed351294b5c970fde3bbce095bb91e936a805))
* **pipeline:** rewrite journal-search and harden crew skills ([8eece7c](https://github.com/crespocarlos/el-capitan/commit/8eece7c041253b5350a7a5d88ffcdb80196eaf77))
* **prompts:** always-on trigger, crew and engineering skills, session-start line from a hook (Phase 6) ([5e3eaf2](https://github.com/crespocarlos/el-capitan/commit/5e3eaf28a8c22e1a91d64abdbf2ed4f345dd9430))
* **prompts:** always-on trigger, crew and engineering skills, session-start line from a hook (Phase 6) ([fdd71fc](https://github.com/crespocarlos/el-capitan/commit/fdd71fced14059223b011d77b9f6a3ddccf01ac8))
* **prompts:** cut always-on context and bound tool output ([1972c0d](https://github.com/crespocarlos/el-capitan/commit/1972c0d8947ddd7680c5b90bcde35e8e96a830aa))
* **prompts:** model-facing prose in Jinja2 templates beside its module; prose-in-code lint ([6fd301e](https://github.com/crespocarlos/el-capitan/commit/6fd301e532fa37370d159448e5a0cc163256344f))
* **prompts:** model-facing prose in Jinja2 templates beside its module; prose-in-code lint ([fbbac23](https://github.com/crespocarlos/el-capitan/commit/fbbac230f721d9549f84e71d303535117a00cad6))
* **prompts:** move the dispatch and resume lines into templates; prose-in-code catches short model-facing literals; quote CI template lists ([256fdd9](https://github.com/crespocarlos/el-capitan/commit/256fdd9c182b2b3a51781818826fdf186109d525))
* **prompts:** one owner per contract phrase, enforced by the single-contract-owner lint ([5142bf8](https://github.com/crespocarlos/el-capitan/commit/5142bf8067124aff3d29ee8e7f95db93ecfc2f2a))
* **prompts:** one owner per contract phrase, enforced by the single-contract-owner lint ([546c23a](https://github.com/crespocarlos/el-capitan/commit/546c23a8677fb7622b063b77bd9186e2bd662156))
* remove the builder, task state machine and spec guard ([#174](https://github.com/crespocarlos/el-capitan/issues/174)) ([d9dbb74](https://github.com/crespocarlos/el-capitan/commit/d9dbb741b8132a76e57d18166f4da0832a01d2e0))
* **resolver:** challenge threads and refuse a doubtful reject ([62ca1fc](https://github.com/crespocarlos/el-capitan/commit/62ca1fcc9bcdc53bbcc34a354d6fa818bbc76009))
* **resolver:** load guidance, ask intent, and decide rather than apply ([b10e5b6](https://github.com/crespocarlos/el-capitan/commit/b10e5b6d7b77a412e8cb82ac3f82dda5dac2b6c1))
* **review:** drop the layers agent; code-quality runs on request ([#180](https://github.com/crespocarlos/el-capitan/issues/180)) ([86b78ca](https://github.com/crespocarlos/el-capitan/commit/86b78ca2ec33b09de07d105d43734c9587e88d36))
* **review:** give read-only agents their evidence by package ([#171](https://github.com/crespocarlos/el-capitan/issues/171)) ([9979233](https://github.com/crespocarlos/el-capitan/commit/9979233a2c8d4415c15f7ff3ca9094a74ea4e02d))
* **review:** one typed Layer record for the layer map; remove the unused normalize command ([3e4cc9d](https://github.com/crespocarlos/el-capitan/commit/3e4cc9d0da82b067c5b4bb607ce386a58310d755))
* **review:** one typed Layer record for the layer map; remove the unused normalize command ([7551a0c](https://github.com/crespocarlos/el-capitan/commit/7551a0c47e2bbcb89f3a91226479e1a1558f7f0a))
* setup in one call for every crew workflow, PR-head files in one GraphQL call (Cursor speed phase C) ([a9f7c4e](https://github.com/crespocarlos/el-capitan/commit/a9f7c4e62990bb1e22676f38db294df56bb345e5))
* setup in one call for every crew workflow, PR-head files in one GraphQL call (Cursor speed phase C) ([919fff2](https://github.com/crespocarlos/el-capitan/commit/919fff2cf78accb39dac300fa5953952c92bf67b))
* **slim:** move the TUI to its own workspace package, drop unused recordings, restore prompt headroom ([#152](https://github.com/crespocarlos/el-capitan/issues/152)) ([877396a](https://github.com/crespocarlos/el-capitan/commit/877396ac6756167bf965cb01c56d2f18c2c537f1))
* smaller prompts for every agent (Cursor speed phase D) ([06208ff](https://github.com/crespocarlos/el-capitan/commit/06208ff1b737ed7989fc64de8a5a66a615230883))
* smaller prompts for every agent (Cursor speed phase D) ([d837bf3](https://github.com/crespocarlos/el-capitan/commit/d837bf30cc58d39c349872a8f2cbc0a025098332))
* SPEC.md metadata in YAML frontmatter (python-frontmatter), migrated by install; templates only in the spec-writing skill ([f288c4d](https://github.com/crespocarlos/el-capitan/commit/f288c4da54d1726184f1ddca63398515b85756db))
* SPEC.md metadata in YAML frontmatter (python-frontmatter), migrated by install; templates only in the spec-writing skill ([f4421c5](https://github.com/crespocarlos/el-capitan/commit/f4421c574e5e991da3078317fc3406aa1c8d2085))
* **spec:** the explorer's research questions are arguments of prepare, not a hand-filled file ([97f9257](https://github.com/crespocarlos/el-capitan/commit/97f9257cc24c996697fed43ff47f4bd0580925c3))
* **spec:** the explorer's research questions are arguments of prepare, not a hand-filled file ([c18f01f](https://github.com/crespocarlos/el-capitan/commit/c18f01fffac52a6b035c83799bdc843882130d09))
* task_report docstring back under the module cap after merging main ([5379fa6](https://github.com/crespocarlos/el-capitan/commit/5379fa6a0434dbec14553293d1772dd11c21e719))
* **tools:** adopt Ruff, merge modules, split crew-task/crew-verify ([bbf14af](https://github.com/crespocarlos/el-capitan/commit/bbf14afa4da9e6038887e6efdb2dfc0594d736fc))
* **tools:** adopt Ruff, merge modules, split crew-task/crew-verify ([b96484a](https://github.com/crespocarlos/el-capitan/commit/b96484acea0cae3f81e636693aa5d17b7da4cab5))
* **tools:** cap every package and finish git migration ([c192cd1](https://github.com/crespocarlos/el-capitan/commit/c192cd19305f295d12872c7d596e0c6dfc82f245))
* **tools:** catalog kinds, manifest install, crew- command names ([f71b045](https://github.com/crespocarlos/el-capitan/commit/f71b0452215f96b1957d9c319bb3a6a4fe99cc9c))
* **tools:** centralize git access behind lib/git ([6ee5064](https://github.com/crespocarlos/el-capitan/commit/6ee5064bedb9172c804ac84237555f1ca48ec40f))
* **tools:** group tool folders and enforce naming standard ([739bb02](https://github.com/crespocarlos/el-capitan/commit/739bb025fe0022ab6d3ef504db1fdcdaac49663b))
* **tools:** namespaced modules, shared lib, typed functions ([5cb3597](https://github.com/crespocarlos/el-capitan/commit/5cb3597f521ea3acdf50b3d48bda3bd455e8b069))
* **tools:** split lint, task, and evals modules under 200 lines ([4b33bd1](https://github.com/crespocarlos/el-capitan/commit/4b33bd1aeca2b35e7b204d67d944ecd8096c8ac9))
* **tools:** split mem and review-findings into modules ([ec668c6](https://github.com/crespocarlos/el-capitan/commit/ec668c613b92ea86f4b6483a7b2574603fb7e33d))
* **tools:** typed records, path safety, and idiom sweep ([9f8c2c6](https://github.com/crespocarlos/el-capitan/commit/9f8c2c6df5a5129c71fb00a698b1b69283ce7c70))

## 0.1.0 (2026-11-27)

The baseline: the first version release-please tracks. It includes persistent memory, hook
adapters for Cursor and Claude Code, the guard hooks, and `crew-lint`; earlier history is in
`git log`.
