# Laserforce Simulator

A Django application that simulates competitive laser tag (Laserforce SM5) matches and surfaces the resulting analytics. This is the single domain context for the project; the three Django apps (`teams`, `matches`, `core`) share one ubiquitous language defined below.

## Language

### Match structure

**Match**:
A contest between two teams, decided over exactly two **Rounds**; the teams swap colours between rounds and the winner is decided by rounds won, then cumulative points.

**Round**:
One 15-minute simulated game, usually within a **Match** (persisted as `GameRound`); one played on its own is a **Single Round**.
_Avoid_: "game" (informal — say **Round**), "match" (a Match is the pair, not one round)

**Single Round**:
A **Round** played on its own, outside any **Match** — a sandbox-only one-off with no colour swap and no second Round.
_Avoid_: "standalone round", "detailed round"

**Simulated round**:
A **Round** produced by the **Simulator**, carrying `GameRound.is_simulated = True` — the provenance distinction that drives the "[Simulated]" watermark on the **Round report** (RV-03). A Round paired with an **Actual game log** is an **Imported round** instead.
_Avoid_: inferring simulated-vs-real from `rng_seed` presence (a null seed means "predates SIM-07", not "real game") — provenance is the explicit `is_simulated` flag.

**Live round**:
A **Simulated round** a person **drops in** to: from the tick they join, they play one slot and the **Simulator** plays the other eleven. It is never saved as a Round and never counts in career stats.
_Avoid_: "live game" for an **Imported round** or a Round shown on Playback

**Shared game**:
A **Live round** several people play at once, each in their own slot, from a lobby one of them hosts. Joining needs no **Account**; hosting does. The Round is not saved; each person's result is, apart from all career stats.
_Avoid_: "multiplayer match", "Match" (a Shared game is one Round)

**Hosted lobby**:
A game of `fps_sm5` on a player's own PC that the site lists, so that others can find and join it. It is not simulated, and the site keeps nothing of it once it closes. Its screen is called "Game lobbies".
_Avoid_: using it for a **Shared game**'s lobby, which is on this site

**Actual game log**:
The recording of a game that was really played, kept unchanged as the `.tdf` file it came in, from a Laserforce arena or from the owner's game `fps_sm5`, or as one round of an `fps_sm5` **Match file** (IMPORT-13). It is paired with exactly one **Imported round**. Sample logs live in `Screenshots_and_video_examples/sample_games/`.
_Avoid_: treating an Actual game log as a **Replay** (a Replay re-runs the **Simulator** from an **RNG seed**; an Actual game log is recorded real-world play, never re-simulated).

**Match file**:
The `.json.gz` file `fps_sm5` saves for one whole match, every round of it. It holds the game's own scorecards, **MVP score** parts, special points and which players were bots, so an **Imported round** made from one shows those and not values worked out here.
_Avoid_: confusing it with a **Match** (importing one makes an **Imported game**).

**Host key**:
A long-lived key that lets one game server add **Match files** to one **Account**, and nothing else. It works until it is taken back.
_Avoid_: calling it a password or a token (an access token lasts minutes and is a person's).

**Imported round**:
A **Round** read from an **Actual game log** (`is_simulated = False`). It is never part of a **Match** but always part of one **Imported game**, its values are the ones the log recorded, and it may have uneven teams, end early, or lack live **Lives** and **Shots** when the log is an old one.
_Avoid_: calling it a real round (an `fps_sm5` game is imported too); replaying one from an **RNG seed** (it has none).

**Imported game**:
One played game read from one or more **Actual game logs**: the consecutive rounds of one `fps_sm5` match, or the single round of a real arena log. The import groups them (`ActualGameLog.game_key`); Match History lists one row per Imported game.
_Avoid_: calling it a **Match** (it has no Match row, winner or rounds won).

**Imported Team**:
A **Team** made by importing an **Actual game log** (`Team.is_imported`). It holds the players of every log that named that side, so a player is matched again in the next import. It is left off the Teams and Players lists and every Team or Player picker except head-to-head (IMPORT-06), and stays reachable from its **Imported rounds**. It is never a valid **Roster**, and it is never simulated.
_Avoid_: listing it with the sandbox Teams, or reading its "Incomplete" roster as a broken Team.

**Round report**:
The single-**Round** PDF export at `GET /api/rounds/<id>/report/` (RV-03) — round summary, scoreboards, per-player table, and resource summary, generated server-side with ReportLab. A **Simulated round** is stamped with a "[Simulated]" watermark; it ends with the shots, lives, points and SP charts (RV-05). One player's part of a Round has its own PDF, at `GET /api/rounds/<id>/players/<player_id>/report/` (HX-03).

**Persistence fidelity**:
The depth at which a **Simulated round** is written to the DB — one of three cumulative tiers, `scores` ⊂ `combat` ⊂ `full` (GEN-01). `scores` persists only the `GameRound` / `PlayerRoundState` rows (final scoreboard); `combat` adds the who-hit-who combat **GameEvent** log (tag / missile / resupply / down / elimination) plus `highlights_json`, but **not** movement; `full` adds the movement events + per-Advance `route` + `cell_occupancy_json` for **round-playback**. **A persistence tier, NOT a compute tier** (grilled 2026-06-25): because movement drives combat (LOS gates who can tag whom), the **Simulator** always runs the full per-tick loop to produce *any* scores — the tiers differ only in *what `flush_to_db` writes*, so the **same RNG seed reproduces the identical game at every tier**. Recorded on `GameRound.fidelity` (`CharField`, choices `scores`/`combat`/`full`, `default="full"` — legacy rows hold events + movement, so `full` is true for them, no backfill per [ADR-0004](docs/adr/0004-simulation-data-is-disposable.md)). Because `rng_seed` is persisted, a `scores`-tier round stays re-playable at a higher tier later by re-simulating its seed.
_Avoid_: calling it a "compute tier" or a "fast scores estimator" — a genuinely cheaper scores-only model (a separate non-spatial estimator that would *not* match full-fidelity scores) is explicitly deferred; the GEN-01 tiers always compute the identical game.

**Roster**:
The six **Players** fielded by a **Team** for a match — one of each role plus one duplicate.

### Teams and players

**Team**:
A named group of exactly six **Players**, one per **Role** plus one duplicate role. A Team (and its Players) belongs to exactly **one** context — the sandbox, or a single **League** — and is never shared across them; this ownership is a convention, **not** schema-enforced (there is no Team→League FK; `Season.teams` is M2M and sandbox tournaments can "select existing" Teams), so any operation that identifies a Team's owner must do so by **PK/FK identity, never by name** (Team and Player names may legitimately overlap across contexts).
_Avoid_: assuming a generated League Team is shareable with another League or the sandbox; matching Teams/Players by name when resolving ownership (e.g. for **Delete League**) — names collide, only PKs/FKs are reliable.

**Player**:
A team member assigned a **Role**, carrying 19 numeric **Stats** that the simulator uses as behavioural weights. Owned by exactly one **Team** (single-CASCADE `Player.team`), and therefore by that Team's one context — never shared across leagues or with the sandbox (see **Team**).

**Role**:
One of the five SM5 positions — **Commander**, **Heavy**, **Scout**, **Medic**, **Ammo** — determining a player's resources, mechanics, and simulated behaviour. Only **Scout** may appear twice in a roster.

**Commander**:
The role that can fire a **Nuke**; high resources, no resupply ability.

**Heavy**:
The heavy-hitter role; always **Downs** a target in one **Hit** but fires at half rate.

**Scout**:
The mobile skirmisher role; its **Special** is **Rapid Fire**, and it is the only duplicable role.

**Medic**:
The support role that **Resupplies** allies' **Lives**.

**Ammo**:
The support role that **Resupplies** allies' **Shots**.

**Stat**:
One of a player's 19 numeric attributes (0–100) that bias simulated decisions; not skill points, never consumed in-game.

**Overall rating**:
One 0-100 number for how good a player is: their **Stats** weighted by skill area (awareness 50%, positioning 10%, physical 15%, adaptability 10%, communication 10%, mechanical 5%), chosen to put real players close to LFStats' order (SM5-09, [ADR-0057](docs/adr/0057-the-overall-rating-follows-lfstats.md)). The four synergies and `resupply_efficiency` do not count. Salary, seeding, draws and **Potential** go by it. The simulator uses the **Skill rating** instead.

**Preferred-role boost**:
A flat multiplier (capped at 100) applied to a player's **Stats** during simulation when their game **Role** is one of their preferred roles; affects simulation only, never the stored stat or **Overall rating**. It is ×1.0 (no bonus) since the LFstats calibration; it was ×1.2.

**Free Agents Team**:
The reserved system **Team** named `"Free Agents"`, identified by magic name (no `is_system` field). Holds generated players who were not assigned to a regular Team via the **LG-00 generation** flow's `num_teams = 0` branch. Filtered from the Teams list via the new `Team.objects.regular()` manager method; visible via the Players tab (LG-00c). Has no slot FKs filled — `is_valid_roster` returns False, by design (the Free Agents Team is a player container, not a competitive roster). Auto-created on first use via `Team.objects.get_or_create(name="Free Agents")`.
_Avoid_: treating the Free Agents Team as a playable Team (it can't pass `is_valid_roster`); creating a second Free Agents Team (auto-created by name; reused).

**LG-00 generation**:
The bulk player-creation flow at `/teams/generate` in the SPA (`POST /api/teams/generate/`). Two output modes — `num_teams ≥ 1` creates new Teams with auto-filled rosters + optional bench; `num_teams = 0` creates a flat pool of players on the **Free Agents Team**. Stat values are randomised by Gaussian draw (mean / std-dev user-configurable). Distinct from a **Roster import** (LG-00b) and from the per-player edit form.

**Roster import**:
The CSV-driven bulk player-creation flow at `/teams/import` in the SPA (`POST /api/teams/import/`), with a `GET /api/teams/import/template/` companion that returns a downloadable header-plus-example template. Rows are routed to **Teams** by a required `team` column — existing Teams are appended to, missing Teams are auto-created. The required `role` column drives **slot assignment only** (the value names the `slot_*` FK the Player fills); an optional `preferred_roles` column carries the comma-separated **Preferred-role boost** roles. All 19 **Stat** columns are optional and default to 50; the five profile columns (`age`, `started_playing_age`, `total_games`, `home_site`, `height`) are required. The import is **all-or-nothing**: the whole `POST` runs under `@transaction.atomic`, and any error — unknown header, invalid role, out-of-range stat, `(team, name)` duplicate, in-file slot over-fill (≥ 2 of any non-Scout role on the same team, or ≥ 3 Scouts), or collision with an already-filled slot on an existing Team — rejects the file with a per-row error list and writes nothing. Distinct from **LG-00 generation** (random Gaussian stat draws, no user-supplied roster) and from the per-player Add Player form (one Player at a time, current-Team only).
_Avoid_: treating Roster import as a way to *overwrite* an existing Team's slots — collisions are rejected, not silently replaced; treating a bench-vs-slot decision as the importer's job — `role` names the slot and an over-fill is an error, not a fallback to bench.

**Player development**:
The end-of-season, **age-driven** recomputation of a **Player**'s 19 **Stats** — modeled faithfully on the ZenGM development engine (LG-04). At a **League**'s season rollover, every Player in the **developing set** — the players on the League's carried-forward **Teams** plus the players in its **free-agent pool** — ages **one year** and has each Stat nudged by a per-stat **age curve**: young players trend up, players peak in their mid-to-late 20s, and older players decline (increasingly fast), with random noise and per-stat change limits, then clamped to 0–100. Each of the 19 Stats carries its own age curve (athletic stats fade earliest, awareness/skill stats persist longest). **Games played does NOT feed development** — production never changes ratings; the `Player.total_games` counter is **cosmetic only** (ticked at each rollover: an active Team player by their real regular-season appearance count, a free-agent-pool player by a smaller random amount). Development is **persisted** (it mutates the live Player Stat fields in place) and **random** (a fresh RNG per rollover; no stored seed — the **Ratings history** row is the audit trail). In a **Finance-toggle**-ON League the per-player base age-change is additionally scaled by the team's **Coaching effect** (FIN-02) — well-coached teams develop faster and neglected teams slower; a Finance-OFF League is unaffected (effect 0, byte-identical to LG-04). Distinct from **Potential** (LG-05 — a *projected* peak overall, not the realised stat change; **never** touched by coaching).
_Avoid_: treating games-played / in-game production as a development input (it is cosmetic — ZenGM production feeds a *value* score, never ratings); treating development as a global once-per-year event (it is **per-League**, fired by *that* League's rollover — a Player not in a rolling League does not age); applying it at Season *completion* (it is a **preseason** event — it fires as a roster enters the *next* Season via `next_season`); confusing it with **Potential** (development is the realised age-curve stat change; Potential is the projection).

**Ratings history**:
The per-(**Player**, **Season**) snapshot of a Player's 19 **Stats** + age + **Overall rating** — the persisted audit trail of **Player development** across a **League**'s life (the ZenGM `p.ratings[]` analogue, persisted as one `PlayerSeasonRating` row per Player per Season, `unique(player, season)`). A **baseline** row is written at **League** create time (the as-generated Stats, no development); a **developed** row is written at each `next_season` rollover (the post-aging Stats for the Season being entered). So a Player's history reads `[baseline(S1), developed(S2), developed(S3), …]`, one row per Season. The row also reserves a (nullable) **Potential** value that LG-05 fills. The live `Player` Stat fields remain the **source of truth** the **Simulator** reads; the Ratings history row is a frozen historical snapshot, never read back into simulation.
_Avoid_: treating the live `Player` Stat fields as the history (they are only the *latest* state — the per-Season trail lives in the Ratings history rows); reading a Ratings history row back into the **Simulator** (it is a read-only snapshot for charts/audit; the live Player fields drive play); expecting a row per Season for a Player who joined mid-life (rows begin at the first rollover that includes the Player, plus the create-time baseline for founding members).

**Potential**:
A **Player**'s projected peak **Overall rating** — a *scouting estimate* of the ceiling the Player will reach, computed (LG-05) by **forward-projecting the ZenGM age curve**: the same **Player development** math (`matches/development.py`) is rolled forward year-by-year from the Player's current age **with noise suppressed** (the mean path), and the **maximum projected Overall rating** along that path is the deterministic *ceiling* (≥ the Player's current Overall by construction, since the path starts at the current Stats). The stored Potential is that ceiling plus a **scouting wobble** — a gaussian noise whose width derives from the team's **scouting budget** (higher budget ⇒ tighter estimate, lower ⇒ noisier) — then **floored at the current Overall rating** (a scout never predicts a Player will regress below their current average) and capped at 100. Recomputed **every season-end** alongside development (on the post-development Stats and incremented age), it is a **noisy estimate that moves each rollover**, *not* a fixed number. Stored on the **live `Player.potential` field** (the current estimate, mutated in place like the Stats) and snapshotted into the (nullable) `PlayerSeasonRating.potential` column (the **Ratings history** audit trail). The **scouting budget** is a *fixed default constant* in LG-05 (every Player wobbles by the same amount); it becomes a real per-team allocation in **FIN-03** (the **Scouting estimate edge**), so a Finance-ON Team's scouting **Budget level** tightens or widens its own players' wobble. Distinct from **Player development** (the realised age-curve Stat change) and from **Overall rating** (the current mean, not the projection).
_Avoid_: treating Potential as a deterministic value (the stored figure carries scouting noise and is re-estimated each rollover); deriving it from a static current-stats heuristic (it is a *forward projection* of the age curve, the ZenGM-faithful framing — the PLAN's "derived from current stats" wording is superseded the same way LG-04's "experience" framing was); letting it fall below the current **Overall rating** (the floor is hard); reading it back into the **Simulator** (Potential, like Ratings history, is never a simulation input — the live Stat fields drive play); the scouting noise consuming the **Player development** RNG (Potential uses its own fresh RNG so LG-04's seeded develop sequence is unperturbed).

### Resources

**Lives**:
A player's remaining respawns this round; losing the last life is **Elimination**.

**Shots**:
A player's remaining ammunition; firing consumes one, reaching zero requires a **Resupply** (or the Ammo role).

**Shields**:
Per-life damage buffer; a **Hit** that takes shields to zero is a **Down** (costs one **Life**, shields reset to max).

**Special points (SP)**:
The charge resource accumulated by scoring that is spent to activate a role's **Special**.
_Avoid_: "special" alone (overloaded — say **SP** for the resource, **Special** for the ability)

**Special**:
A role's activatable ability — the Commander's **Nuke** or the Scout's **Rapid Fire**; "activating the special" spends **SP**.

**Missile**:
A long-range attack available to Commander and Heavy, launched at the end of a **Lock** and scored separately from tag points. A launched Missile always hits; the target's **Dodge** happens during the Lock and ends it.

**Dodge**:
The **Action** a player may choose while it is the target of a **Lock**: it stands in place and contorts out of the locker's sights, and with a chance set by its flexibility the Lock ends with no missile spent. A player in the **Reset window** dodges or gets out of sight; an **Active** one mostly shoots back at the locker.
_Avoid_: a missile that misses (a launched Missile always hits); calling a walk out of sight a Dodge (that ends the Lock on sight).

**Resupply**:
A support transfer of a resource to an ally — **Medic** gives **Lives**, **Ammo** gives **Shots**. Needs **Line of sight** to the ally on a map round; a map-less round uses the same zone.

**Combo resupply**:
A single tick in which a requesting player receives both a **Lives** resupply and a **Shots** resupply, from a Medic and an Ammo together.

**Mutual resupply**:
The Medic and Ammo **Resupplying** each other at the same moment, so both packs reset together and both are untaggable for the next 4 seconds. Harder to coordinate than the Ammo alone tagging the Medic, which is the usual way to give the Medic a head start before a **Base run**.
_Avoid_: "swap"; calling it a **Combo resupply** or a double (both supports Resupplying one third player)

**Resupply request**:
An action by any player signalling they need a **Resupply**, resolved at end of tick against eligible nearby support players. On a map round a Commander, Heavy or Scout makes one only on a **Resupply visit**.

**Resupply visit**:
A Commander, Heavy or Scout low on **Lives** or **Shots** (about a third of the cap; a Scout at two-thirds of its **Lives**, CAL-13) walks back to its Medic and Ammo, waits briefly for both, takes its **Resupplies** (as **Combo resupplies** where it can) until it is **Satisfied**, then goes back out and does not start another for 160 ticks, unless it makes a **Critical visit** (CAL-03, CAL-04). Each of them also makes an **opening visit** as the **Round** starts, before going out (CAL-09). A Medic gives no **Lives** to a teammate above two-thirds of its cap (CAL-13). Map rounds only.
_Avoid_: calling one Resupply a visit; in `round_probe` a visit is measured from the Resupply events (a gap of 15 s or less), which is not the engine's visit.

**Critical visit**:
A **Resupply visit** started at 30% of the cap or less in **Lives** or **Shots**. It skips the normal 160-tick wait between visits but has its own shorter one, 80 ticks (CAL-04).

**Satisfied**:
How a **Resupply visit** normally ends: the visitor's **Lives** and **Shots** are each at least two-thirds of the cap, or it has received two **Combo resupplies** on the visit (CAL-04).
_Avoid_: "full"; a visit rarely refills every Shot.

**Join**:
A support's walk to the nearest spot that sees a visitor it cannot see while its partner support already sees it, so both can Resupply it together (CAL-04).

**Ammo leash**:
The rule that brings the Ammo back to its Medic: an Ammo more than 10 squares from where it last saw its Medic for more than 10 ticks walks back to the nearest spot within 10 squares that sees where its Medic was. It changes only where the Ammo walks: an Ammo that chose to hold or hide stays put (CAL-04).

**Backline**:
The Heavy, Ammo and Medic, who hold a position on the map. A Commander or Scout remembers where it last saw the backline and walks there first on a **Resupply visit** (CAL-03).

**Stress failure**:
A support player missing a **Resupply request** because several requests arrived in the same tick. The chance grows with each earlier request that tick and shrinks as the supporter's decision making and teamwork rise.

### Combat outcomes

The shot → hit → tag → down → elimination ladder is the most-confused cluster in this domain; each rung is distinct.

**Shot**:
The act of firing a tagger once; consumes one **Shot**; may **Miss** or become a **Hit**.

**Hit**:
A **Shot** that connects with a target (reduces **Shields**).

**Tag**:
A **Hit** that lands on a valid enemy and scores — the canonical scoring event.
_Avoid_: using "tag" for any **Hit**, or for the act of firing (that is a **Shot**); reading an LFstats "shots hit" as a Tag count (it also counts **Resupplies** and **Base** zaps, so a Medic's 62 shots hit are about 9 Tags)

**Team hit**:
A **Hit** on a teammate in an **Imported round**. It is not a **Tag**: it counts in nobody's tag or miss total.
_Avoid_: calling it **Friendly fire** (that is a **Missile** on a teammate)

**Times tagged**:
How many enemy **Tags** have landed on a player. A **Missile** hit is not one.
_Avoid_: "times hit" for a count that includes Missiles

**Shot cadence**:
The time between one player's consecutive **Shots**, whatever they hit.
_Avoid_: "fire rate" (a rate per minute hides the pauses between exchanges)

**Down / Downed**:
A **Hit** that takes the target's **Shields** to zero, costing them one **Life** and triggering the **Respawn cooldown**.
_Avoid_: "kill", "eliminate" (a Down costs one life, not the round)

**Follow rule**:
The rule that an enemy who **Chases** a **Downed** player cannot **Tag** them until two seconds after they are **Active** again. Moving through the area is never forbidden.

**Trail**:
The corridor a **Downed** or **Resupplied** player leaves: the cells they move through from the Down or Resupply until they are **Active** again, widened to everything within six feet's walk on either side. It never passes through walls. A further Down or Resupply before they are Active extends the same Trail; one after they are Active starts a new one.
_Avoid_: "path" for the corridor (the path is the line the Downed player walked; the Trail is the band around it)

**Chase / Chaser / Chased player**:
An enemy **Chases** a Downed player by advancing ten feet along their **Trail** while inside it. That enemy is the **Chaser**; the Downed player is the **Chased player**. A parallel route outside the Trail is not a Chase, and neither is crossing it.
_Avoid_: "follow" for the act (the **Follow rule** is the rule; the act is a Chase)

**Downed option**:
What a **Downed** player does until they are **Active** again, chosen once at the **Down**: **Stay hidden** (a **Hide**: walk up to 15 feet to a cell no enemy they remember can see, then hold it), **Shuffle to cover** (step up to five feet to the nearest such cell), or **Make a trail** (walk ten feet out and back to their spot, so a **Chaser** who follows is barred). A **Resupply** can also lead to Make a trail. Whatever the option, once the player is **Taggable** it leaves any cell that an enemy it knows to be Active can see, for the nearest cover away from that enemy, and Stay hidden stands only on a cell no such enemy can see.
_Avoid_: reading Stay hidden as "stay on the cell" (since MECH-23 it walks out of sight first); "retreat" for all three

**Hide**:
Getting out of sight, then staying there. A hiding player walks up to 15 feet to the nearest cell that no enemy it remembers can see, preferring cells few places can see, and holds that cell without moving. When a remembered enemy can see it again, it walks to a new cell. A hiding player is as easy to hit as anyone once it is seen: hiding protects only by being out of sight. A support waiting in a **Resupply visit** hides without walking off.
_Avoid_: "hiding miss" (the flat 50% miss on a hider was retired by MECH-23); confusing it with **Hold**, which watches a sightline to shoot

**Tag streak**:
Three **Tags** in a row on the Medic while it is **Active**, each soon after the one before. It means the Medic's spot is not working, whether it was hiding or not, and sets off a **Board flip** or a **Base run**.
_Avoid_: "failed hide" (the Medic need not be hiding); counting a Tag in the **Reset window**

**Board flip**:
After a **Tag streak**, the Medic slips out of sight to a hiding spot far across the arena from the enemies it remembers, stays there a while, then goes back to its usual place near its team. Its Ammo comes along on the **Ammo leash**. A Medic flips at most three times a **Round**; a **Resupply visit** still finds it there.
_Avoid_: "retreat" (it may move toward the enemy base's end of the arena, just not into the enemy **Base**); reading it as the whole team moving

**Base run**:
A Medic or Ammo leaving its place to **Capture** every **Base** it has not yet taken, the farther one first and the nearer one on the way back. It starts when the support's Commander fires a **Nuke** (usually both supports together, the Ammo tagging the Medic just before the blast for a head start), using the **Fuse window** and the seconds the whole enemy team is down, after a **Tag streak** in place of a **Board flip**, or now and then on its own (CAL-06), more often when its team is behind or has fewer players left (CAL-15, CAL-16). Afterwards the support either stays over there as a **Board flip** or goes back to where it last saw its Heavy and hides again.
_Avoid_: "base rush" (the end-of-round push for bases by every role); reading a capture that happens to be in range as a Base run

**Map scale**:
How many real-world feet one square of a map's grid covers, from the map's drawing scale and its square size. Every distance and every player speed is set in feet and turned into squares by the Map scale, so a finer grid on the same map keeps the same real distances.
_Avoid_: reading a square as a fixed distance (on Syracuse's 20 px grid one square is one foot; the hand-built test grids use five)

**Elimination**:
A player losing their last **Life** and being out for the remainder of the round.
_Avoid_: "down" (a Down is one life; an Elimination is all of them)

**Follow-up shot**:
An extra shot the attacker may fire after a **Hit** that did *not* **Down** the target (chain depth capped at 2).

**Reaction shot**:
A shot the defender may fire back after being **Tagged** or **Missed** — it *requires a prior enemy **Shot** at the defender*. Distinct from an **Overwatch shot** (pre-emptive, no prior Shot).

**Crossed shot**:
A **Reaction shot** fired in the same instant as the **Tag** that **Down**ed the shooter: both players faced each other and both pulled the trigger, so both can go Down.
_Avoid_: "trade" for it (a trade is any exchange of Shots)

**Overwatch shot**:
The shot a player in **Overwatch** (a **Hold**ing player) fires automatically the moment an enemy enters its **Line of sight**, *with no prior enemy **Shot** against the holder* — a pre-emptive trigger, the inverse of a **Reaction shot**. A full **Shot** in every other respect: consumes one **Shot**, rolls the normal hit chance, can **Tag**/**Down**, chains a **Follow-up shot**, and provokes a **Reaction shot** from its victim.
_Avoid_: calling it a **Reaction shot** (a Reaction shot is retaliation *after* being shot at; an Overwatch shot fires *first*).

**Field of view**:
The part of the arena a player is looking at: a cone round its **Heading**, inside its **Line of sight**. A player shoots at an enemy who stays in it sooner and sooner.
_Avoid_: using it for the **Line of sight**, which is what walls allow on every side

**Heading**:
The way a player faces: where it walks, or the enemy it is trading with; standing still, the enemy it expects.

**Spotting**:
Noticing an enemy in **Line of sight**: at once inside the **Field of view** or right beside the player, by a chance glance anywhere else (better player awareness, likelier). Only a spotted enemy is remembered or shot at, and it stays spotted until it leaves sight. An attacker the player had not spotted draws fewer **Reaction shots**.

**Focus fire**:
Preferring a target that a teammate has just hit and that is not **Down** yet.

**Cover**:
What a **Heavy** or **Scout** nearby does for a teammate who said they are low on **Lives**: go to where they can see the teammate and stay there. Everyone who heard it shoots first at the enemies who have that teammate in sight.
_Avoid_: reading it as hiding behind a wall

**Re-sighting**:
An enemy a player remembers coming back into its **Line of sight**. The player attempts a **Shot** at it on that tick, without waiting to roll the Action; the better its player awareness, the likelier. Both players of a trade can have one, so the one who steps out is shot at as it shoots.
_Avoid_: calling its Shot a **Reaction shot** (no enemy Shot is needed) or an **Overwatch shot** (the player is not **Hold**ing)

**Same-target rule**:
The player who last hit someone cannot **Tag** them again in their **Reset window**, until that player hits anything else (an enemy, a **Base**, a teammate) or anyone else hits the target, a **Resupply** included. Once the target is Active again the rule is over. A Shot fired against the rule is spent and misses.
_Avoid_: "lock" (a **Lock** is a missile's)

**Re-tag**:
Going after a **Down**ed enemy to **Tag** it again in its **Reset window**. A player who saw the enemy go Down keeps the cell where it last saw it in sight, or walks to a cell that sees it, and attempts a **Shot** the moment the enemy is **Taggable**. Not everybody who could go does. The **Same-target rule** makes it mostly a teammate's Tag, not the first tagger's.
_Avoid_: reading it as a chase (the **Follow rule** still bars a **Chaser**)

**Hunt**:
What a team's Commander, Heavy and Scouts do once the other team has two players left or fewer: they share where they last saw them, go there, and sweep the arena when nobody has.
_Avoid_: reading it as a chase (the **Follow rule** still bars a **Chaser**)

**Miss**:
A fired **Shot** that does not connect.

**Early shot**:
A **Shot** a waiting player fires at a **Down**ed enemy just before the enemy is **Taggable** again. It is spent and always **Miss**es; the better the player's game awareness, the rarer it is.

**Nuke**:
The Commander **Special** that, after a **Fuse window**, eliminates lives across the enemy team unless cancelled.

**Fuse window**:
The delay between a **Nuke** being fired and it detonating, during which **Downing** the firing Commander cancels it.

**Nuke cancellation**:
A **Nuke** that is dropped without detonating because its firing Commander was **Down**ed (**Shields** to zero) or eliminated during the **Fuse window** — the **MECH-05** rule. A Down clears the Commander's `special_active_until`, disarming the pending nuke (since 2026-11-07 in `record_down` itself, so a **Missile** Down disarms it too; a Resupply inside the **Fuse window** also disarms it, which is why a support almost never resupplies an arming Commander: about 1% of nukes in the sim, 0.4% in the arena). Emitted as a discrete `GameEvent(event_type="nuke_cancelled")` at the **Down/disarm tick** (the dramatic "nuke stopped" moment, RV-02), *not* at the would-be detonation tick. The cancelled nuke is **left in the pending queue** (an emit-only flag prevents a duplicate at drain time) so nuke-reaction behaviour is unchanged — RV-02 records the cancellation without altering any mechanic. Before RV-02 the cancellation left only the activation trace in the log and no resolution row. Distinct from a **Nuke** detonation (`event_type="special"`, description "nuke detonates").
_Avoid_: reading a nuke activation with no detonation as proof of cancellation by inference — the cancellation is server-emitted on its own event row (mirrors the **Locking / Missiled** single-source rule); removing the cancelled nuke from the pending queue at the Down tick (it would change nuke-reaction flags and drift seeded games).

**Call-out**:
A player telling teammates about something they saw (a **Nuke** starting, a **Down** and where it
happened, their own **Shots** and **Lives**) so teammates can react without seeing it themselves.
_Avoid_: calling every shared enemy position a Call-out (that is the general communication share)

**Status call**:
A **Call-out** about the caller: low on **Lives** or **Shots**, looking for the supports on a **Resupply visit**, or, for a **Commander**, **Down**. Teammates in range remember it for a short while, and a **Medic** or **Ammo** who hears it answers with where they are.

**Rapid Fire**:
The Scout **Special** that removes the shot-rate cooldown while active.

**Lock**:
A Commander or Heavy holding their sights on one valid enemy without pulling the trigger. The pack sounds three tones as the Lock builds; only once the third tone has sounded does pulling the trigger launch the **Missile**, and only then is the missile spent. A Lock ends with no missile spent when the target **Dodge**s out of the sights, when someone walks into the sight line, when the locker aims at another player for more than half a second (which starts a new Lock on them), or when the locker pulls the trigger early, which fires an ordinary **Shot** (often on purpose, to land a **Tag** before the target gets behind a wall). A player holds at most one Lock at a time. Most Locks are on a player in its **Reset window**, who cannot shoot back; a simulated locker then holds its fire until the Missile leaves.
_Avoid_: reading a Lock as a launched missile (a Lock can end without one); calling anything but the target breaking the Lock a dodge.

**Locking event**:
The `GameEvent` row written when a **Lock** starts (`event_type="locking"`). Nothing is spent at a Locking event: every one ends in exactly one **Missiled event** (the launch) or one **Lock cancelled event**, unless the round ends first (MECH-21, ADR-0050).
_Avoid_: reading a Locking event as a fired missile (it was before MECH-21, under ADR-0011).

**Missiled event**:
The `GameEvent` row written when a **Lock** launches its **Missile** (`event_type="missiled"`). A launched missile always lands on the locked target, so every Missiled event is a hit; the missile is spent here. The missile log counts **locks** (Locking events), **missiles** (Missiled events) and their **conversion** (missiles / locks).
_Avoid_: a missed missile in a **Simulated round** (there is none since MECH-21: a target that gets away breaks the Lock, which is a **Lock cancelled event**).

**Missile miss**:
A **Missile** in an **Imported round** that was launched and spent but hit nothing. The **Simulator** never produces one.
_Avoid_: counting it among the missile log's missiles (those are the hits).

**Lock cancelled event**:
The `GameEvent` row written when a **Lock** ends without a launch (`event_type="lock_cancelled"`), at the tick it ends, with one reason: **sight** (the locker lost the target), **dodge** (the target's **Dodge** succeeded), **shot** (the locker fired an ordinary **Shot** instead), **retarget** (the locker started a new Lock on someone else), **down** (either player was **Down**ed) or **out** (either player was eliminated). No missile is spent.
_Avoid_: calling every cancel a dodge (only the target breaking the Lock is one).

**Friendly fire**:
A **Missiled event** where `actor.team_color == target.team_color` — a player hitting their own teammate with a **Missile**. Server-emitted on the event row as `metadata["friendly_fire"]: bool`, never derived view-side, so the view code stays dumb and the contract is single-source. Friendly fire hits **count as missiles** in the missile-log conversion summary — the missile landed; the friendly-fire flag carries the qualitative distinction rather than discounting the hit. Rendered with a CSS class containing the substring `friendly-fire` so the row is visually distinguishable. Tag events have no analogous flag — friendly fire is a missile-specific qualifier in this codebase.
_Avoid_: deriving friendly-fire status from team-colour comparison at the template layer (the server emits the bool); excluding friendly fire from the missile count (the missile landed, just regrettably).

### Time

**Tick**:
The simulator's atomic time step **and the canonical time unit of the system**. One tick is 0.5 real seconds; a round is 1800 ticks. Every value the code touches — persisted DB columns, `GameEvent.timestamp`, the survived sentinel, simulator constructor arguments, and the REST API — is in ticks.
_Avoid_: frame, step, iteration; using "seconds" for anything stored, compared, or returned by the API

**Second**:
A **display-only** derivation, `ticks / 2`, applied solely at human-rendered output (HTML templates and the `score_averages` / `game_analysis` CLI). Never persisted, never compared internally, never returned by the API.
_Avoid_: treating seconds as a stored or API unit; the inverse of the pre-TIME-01 rule

**Respawn cooldown**:
The 8 seconds after a **Down** before a player is fully active again, split into the **Not-targetable window** then the **Reset window**.

**Active**:
A player not in the **Respawn cooldown**. Only an Active player can fire a **Shot**, launch a **Missile**, give a **Resupply**, use a **Special** or **Capture** a **Base**; a Downed pack does none of these until the cooldown ends.
_Avoid_: "alive" (a Downed player still has **Lives** and keeps moving)

**Taggable**:
A player outside the **Not-targetable window**: Active, or in the **Reset window**. A Shot at a player who is not Taggable is not a Shot at all: nothing is fired and no **Miss** is counted. The one exception is an **Early shot**.

**Not-targetable window**:
The 0–3 s immediately after a **Down** when the player cannot be **Tagged**.

**Reset window**:
The 4–7 s after a **Down** when the player is **Taggable** again but not yet fully active. Distinct from the **Not-targetable window**.

**Uptime breakdown**:
The per-player split of a round into active, reset-window, not-targetable, and derived dead-time **ticks**; these reconcile to the 1800-tick round duration and drive the `score_averages` view (which divides by 2 for its seconds display).

### Arena and space

**Arena map**:
An uploaded venue layout, processed into a **Cell** grid with precomputed **Sight lines**; optional for a round. Shared reference data: every **Account** may read and edit every Arena map. An Arena map is **in use** while any non-completed **Season** references it (its **Map pool**, its map rotation, or a **Conference** rotation); an in-use map cannot be deleted.
_Avoid_: treating an Arena map as an **Ownership root**; deleting a map out from under a running Season (its fixtures would silently fall back to the 3-zone model).

**Cell**:
One square of the arena grid — the unit of player position and movement.
_Avoid_: "tile", "square"

**Zone**:
The territorial classification of a region — **red**, **neutral**, or **blue** — used for scoring and the map-less fallback.
_Avoid_: using "zone" for a **Cell**, for **Zone size**, or for an arbitrary map region

**Zone size**:
The pixel granularity at which an **Arena map** is divided into **Cells**; map configs are keyed by it. Not a **Zone**.

**Map key**:
The short text that names an `fps_sm5` map (`greybox`), stored on the **Arena map** loaded from it. An imported game carries the same key, which is how it finds its map. Unique; an uploaded map has none.
_Avoid_: using it for an Arena map's name or id

**World grid**:
Where an **Arena map**'s **Cells** sit in the `fps_sm5` world: the world position of the grid's top-left corner in metres, the size of a Cell in metres and in pixels, and the number of rows and columns. It turns a recorded world position into a pixel and a Cell.
_Avoid_: confusing it with **Map scale** (feet per square, which every map has)

**Position track**:
Where one player of an **Imported round** stood and which way they faced, recorded every **Tick** by `fps_sm5`. Playback draws it on the **Arena map**. It has a gap wherever the player was out of the arena. A real Laserforce log has none.
_Avoid_: calling it a route or a **Movement trail** (those are the **Cells** a simulated player walked)

**3-zone fallback**:
The map-less behaviour where the arena is just red/neutral/blue **Zones** with no **Cells** or **Sight lines**; used when a round has no **Arena map**.

**Base**:
A scoring objective on a raised platform — each team's home base plus up to four neutral bases — that can be **Captured**.

**Base hit**:
A **Shot** on a **Base** in an **Imported round** that has not yet captured it; it costs a **Shot** and scores nothing.

**Base capture**:
Interacting with a **Base** in range to score it (also called base destruction for enemy/neutral bases).

**Line of sight (LOS)**:
Whether one **Cell** can see another, after walls and elevation; the basis for **Tag** eligibility when a map is active.

**Sight line**:
A precomputed, possibly one-directional LOS link between two **Cells**, stored on the map.

**Blocked edge**:
A **Wall** on the boundary between two neighbouring **Cells**, detected from the map image, that blocks LOS across that boundary even when both Cells are floor. Stored in a zone config's `blocked_edges` as `"r,c,e"` (east of the Cell) / `"r,c,s"` (south of it) keys.
_Avoid_: edge wall

**Wall**:
A movement/sight obstruction: **high wall** (blocks both), **low wall** (blocks movement, not sight), **windowed wall** (blocks sight but allows tagging through a directional aperture).

**Elevation / High ground**:
A per-cell height value; higher attackers can shoot over **high walls** and are harder to **Hit** from below.

**Spawn cell**:
A precomputed **Cell** near a team's **Base** where its players start the round. No two players start on the same one.

**Pace**:
How a player moves to its **Goal cell**: a *sprint* is full speed but may miss what it passes, a *jog* is about 60% speed with full awareness.

**Strong spot**:
A precomputed high-LOS defensive **Cell** that **Heavies** position toward.

**Movement adjacency**:
The graph of which **Cells** a player can step between (≠ **Sight line** adjacency — LOS is not reachability).

### Simulation model

**Skill rating**:
One 0-100 number for how good a player is overall: their stats weighted by the six skill areas of Kodama's talk (awareness 35%, positioning 25%, physical 15%, adaptability 10%, communication 10%, mechanical 5%). The gap between two players' ratings, the **skill edge**, moves the chance of a hit between them (CAL-07, [ADR-0053](docs/adr/0053-every-skill-area-counts-in-the-hit-roll.md)).
A better-rated player also does more: hesitates less before a shot, goes for missiles more often, and picks out an enemy Medic in sight (CAL-08, [ADR-0054](docs/adr/0054-better-players-do-more.md)).
_Avoid_: reading it as the **Overall rating**, which weighs the same areas differently.

**Simulator**:
The engine that advances a round tick-by-tick. The project consolidated onto **`BatchSimulator`** as the sole engine (SIM-09, May 2026; [ADR-0002](docs/adr/0002-two-simulation-engines.md) superseded). The legacy `ResourceBasedSimulator` is removed; its view-path responsibilities (`simulate_match`, `simulate_single_round_detailed`, DB-flush) now live on `BatchSimulator`.

**Action**:
The single *deliberate* choice a player makes per tick — **tag**, **only_move**, **hide**, **capture**, **special**, **resupply**, **missile**, **request resupply**, **hold**, or **dodge** (open only to the target of a live **Lock**, see **Dodge**) — chosen by weighted random. Independent of the always-on **Advance**: movement toward the **Goal cell** happens every non-**stationary** tick regardless of which Action was chosen. The Action does not gate movement.
_Avoid_: treating "move" as something done *instead of* acting — movement is decoupled from the Action choice (MOVE-01); the only movement-flavoured Action is **only_move**, which merely *doubles* that tick's Advance.

**only_move**:
The **Action** that devotes the tick entirely to repositioning: that tick's **Advance** covers **twice** the normal distance and no other deliberate effect is applied. Renamed from the legacy `change_zone`; movement itself is no longer gated by this choice.
_Avoid_: the old name `change_zone` (and reading it as "the action that makes you move" — every tick moves).

**Advance**:
The goal-directed **Cell** movement every non-**stationary** player performs **each tick**, toward their current **Goal cell**, a distance set by their **speed** **Stat**. Always-on and independent of the weighted **Action**; suppressed only while the player is **stationary**. Doubled on a tick whose Action is **only_move**.

**Hold**:
The **Action** of taking up **Overwatch**: the player anchors to its current **Cell** and watches its **Sight lines**. A Hold is a *commitment*: once rolled it lasts a fixed stretch with no further Action drawn, and it ends early when the player is **Down**ed or **Resupply**ed, runs out of **Shots** or reacts to a **Nuke**. A Hold**ing** player is **Stationary** (does not **Advance**).
_Avoid_: confusing **Hold** with **hide** — hide seeks a low-LOS cell to *avoid* being seen; Hold deliberately watches a sightline to *shoot* anyone who crosses it.

**Overwatch**:
The state of a **Hold**ing player: every tick, the moment any enemy enters (or **Advances** through) the holder's **Line of sight**, the holder fires an **Overwatch shot** at it pre-emptively. Persists for as long as the **Hold** lasts.

**Stationary**:
The state in which a player does **not Advance** this tick. True only while **hiding** on the cell a **Hide** chose (a hider still walking out of sight Advances), while in **Overwatch** (for the length of a **Hold** — the holder is anchored to its sightline), or when the tick's **Action** is **capture_base** (the player is anchored to the **Base** being captured). Every other Action Advances toward the **Goal cell** while it acts.

**Weight**:
The per-action numeric likelihood, derived from role, situation, and **Stats**, that drives the random **Action** choice.

**Mode**:
How a player currently chooses where to go: **Attack** (hunt enemy Medics and Ammos), **Defense** (take positions that complement their Heavy while resupplying) or **Control** (hold high-value areas of the map). A player has one Mode at a time, starts in their role's default and switches on game-state triggers after a minimum time in the current Mode. A Mode shapes role positioning; reactive overrides still win.
_Avoid_: "zone control" (a **Zone** is only the red/neutral/blue classification); "stance", "behaviour"

**Control cell**:
A **Cell** worth holding in **Control** Mode, derived from the **Arena map**'s **Sight lines** and **Base** positions rather than marked by hand.
_Avoid_: "control zone"

**Goal cell**:
The **Cell** a player is navigating toward via **Advance**. Held under **Goal commitment** between recomputes (the steady-state positioning cascade — action-driven, **Mode** positioning, enemy-base default — recomputes on a fixed tick cadence rather than every tick; a **Mode** or enemy-base Goal cell is drawn from the best-scored nearby cells, teammates' cells and goals counting against a cell, and is held until the player reaches it). **Attack** draws cells that can see a remembered enemy Medic or Ammo, **Defense** draws cells that can see the remembered Heavy (using the **Control** rule with none remembered), and **Control** draws high-value cells and stays 20 ticks on one it reached. **Mode** rules read **Player memory** only. A Commander with **Shots** for a capture and a **Base** left draws a cell in range of that Base, ahead of any Action, and holds it until reached. A tag, missile or resupply Action draws a cell that can see its target (the target's cell when none is reachable), and with no remembered enemy a tag or missile Action draws a cell near the enemy base. In **Defense**, a `resupply_ally` Action sends a support toward its neediest ally only at or below 75% of the resource it restores. The reactive overrides — nuke-reaction, a **Resupply visit**'s goal (which replaced the critical-resource seek of a support's true cell at 30% lives or shots, CAL-03), and score-broadcast seek-medic — bypass the commitment and may set a fresh Goal cell every tick.

**Goal commitment**:
A player holds its current **Goal cell** for a fixed tick cadence (`GOAL_RECOMPUTE_PERIOD_TICKS = 4`) rather than recomputing every tick. Only the steady-state positioning cascade (action-driven, **Mode** positioning, enemy-base default) is throttled; the reactive overrides — nuke-reaction, a **Resupply visit**'s goal, score-broadcast seek-medic — bypass the commitment and may set a fresh Goal cell every tick. Force-cleared on {round start, Goal cell reached, exiting **Stationary** (hide → not-hide, hold → not-hold), a reactive override firing this tick}; on **Down**/respawn the route (**Path commitment**) is always invalidated but the committed goal is cleared **iff** it came from action-driven targeting (tag / missile / resupply / hide) — positioning goals (**Mode** positioning, enemy-base default, `only_move`-driven) survive a Down because the player keeps **Advancing** through the **Respawn cooldown** and the positioning intent is still tactically valid. Distinct from **Path commitment** (the *route* to the goal; both are per-player commitments carried between recomputes, but Path commitment is invalidated whenever a Goal commitment recompute changes the **Goal cell**, while re-picking the same cell leaves the route untouched). Lives on **`BatchSimulator`** (the sole engine post-SIM-09). Internally deterministic (consumes no RNG; serial == parallel, faithful **Replay** still hold) but **not** identical to pre-MOVE-04 seeded games — folded into the same pending post-MOVE-01 Score Calibration re-baseline as MOVE-02 / MOVE-03 (no new obligation).
_Avoid_: confusing **Goal commitment** (commits the destination for a window) with **Path commitment** (commits the route to that destination); reading the cadence as a free optimisation — staler goals deliberately shift pursuit/positioning.

**Movement trail**:
The ordered list of **Cells** a player occupies across a **Round** — every cell stepped through by each **Advance**, in sequence. The record of where a player has *been*; the basis from which **Cell occupancy** is reconstructed for the **Movement heatmap** (RES-04). Distinct from **Goal cell** (where they are *going*) and **Movement adjacency** (where they *could* step).

**Cell occupancy**:
The tick count a player spent in each **Cell** during a **Round** — the per-cell time-in-cell measurement. Reconstructed from the player's **Movement trail** by A* expansion of the intermediate cells across each **Advance** (the compact start/end pair stored on each movement `GameEvent` is widened back into the full route deterministically, mirroring the **Replay** contract). Persisted per round on `GameRound` as a cached aggregate and aggregated across rounds to drive the **Movement heatmap**. Distinct from **Movement trail** (the ordered sequence of cells) — Cell occupancy is the unordered per-cell sum.

**Movement heatmap**:
The visual aggregation of **Cell occupancy** rendered as a per-cell intensity overlay on the **Arena map** image — high-tick cells appear hot, untouched cells are transparent. Surfaces in two places: a single-**Round** view at `/rounds/:id/heatmap` (filterable by player / role / team **Side**), and a multi-round composite on the map editor (every **Round** ever played on that **Arena map**, filterable by team **Side** only). Map-less rounds (3-zone fallback, no `arena_map`) have no Movement heatmap — the view renders a "No map — heatmap unavailable" notice instead of a fallback bar chart (the PLAN.md pre-MAP-integration fallback is dropped; map integration is complete).
_Avoid_: confusing the per-Round heatmap with the multi-round map-editor heatmap (different aggregation scope, different filter set); calling a 3-zone bar chart a "heatmap" (no such fallback exists post-RES-04).

**Path commitment**:
A player follows the single A* route computed when its **Goal cell** was set, re-stepping that cached route each tick rather than re-planning every tick; the route is recomputed only when the **Goal cell** changes, the next route **Cell** is blocked, or the player is knocked off it (Down/respawn). The pre-MOVE-02 behaviour re-derived the route from the current cell every tick and could re-pick among equal-cost routes ("path wobble"); path commitment removes that. Lives on **`BatchSimulator`** (the sole engine post-SIM-09). Internally deterministic (serial == parallel, faithful **Replay**) but **not** identical to pre-MOVE-02 seeded games. Distinct from **Goal cell** (the destination is unchanged; only how the route to it is chosen and held differs).
_Avoid_: reading the path cache as a behaviour-neutral optimisation — it deliberately changes which equal-cost route is walked (MOVE-02 / [ADR-0008](docs/adr/0008-path-commitment-via-goal-keyed-cache.md)).

**MVP score**:
A role-weighted per-player round score emphasising that role's primary contribution; display/ranking only, distinct from points.

**Elo**:
A **Player**'s rating from **Round** results, on the career page: 1500 to start, up after a won Round, down after a lost one, by more the less expected the result was. A Side's strength is the mean Elo of its Players, and all of them move by the same amount. Worked out from the Rounds each time it is read, never stored.
_Avoid_: "skill" (**Stats** and **Overall rating** go into the simulator; Elo only comes out of its results); reading it as individual play (that is the **MVP score**).

**Boldness**:
How far forward a **Commander**, **Heavy** or **Scout** plays, by the lower of their own **Lives** and **Shots**: near the enemy **Base** with plenty of both, on their own side when running out. A player with better resource awareness follows it more strongly, and counts on a **Nuke** the enemy Commander has had time to earn.
_Avoid_: reading it as a **Mode** (it moves the **Goal cell** within one)

**Strain**:
How much losing bothers a player with below-average adaptability, from the score at the last **Broadcast**: the further behind their team, the worse they shoot and decide. Average and better players have none.
_Avoid_: "pressure", "tilt"

**Player memory**:
A player's imperfect, decaying knowledge of other players' last-known **Cells**, refreshed by LOS, **Call-outs** and **Broadcasts**. On a map every choice about a teammate goes by it, by what the player sees now and by **Status calls**; whether a **Resupply** lands still goes by the true state. A player who sees that a teammate is no longer on the remembered **Cell** forgets that cell.

**Broadcast**:
A team- or arena-wide event (nuke activation, score update, medic-under-fire) that updates listeners' **Player memory**.

**Staleness**:
The age past which a **Player memory** entry is no longer trusted; threshold depends on the remembered player's **Role**.

### Reproducibility

**Side** (a.k.a. **Colour**):
The red or blue assignment a **Team** plays for one **Round** — which physical half of the arena and **Base** it starts from. Distinct from **Zone** (the red/neutral/blue *territorial* classification of a region). "The teams swap colours between rounds" (the per-**Match** rule) is one specific reuse of this assignment.
_Avoid_: using "side" for a **Zone** or a **Cell**; conflating the per-**Match** colour swap with **Side alternation**

**Side alternation**:
The **Batch run** policy of flipping which **Team** takes the red **Side** on successive games (game 0 canonical, game 1 flipped, …), so neither team's aggregated stats are biased by any map-side advantage. Deterministic by game index — it never consumes the RNG. Distinct from the per-**Match** colour swap, which flips colours between the *two Rounds of one Match*; side alternation flips between the *independent single Rounds of one Batch run*.

**Orientation**:
The per-game side assignment under **Side alternation**, recorded as a `flipped` boolean. The reproducible unit of a batch game is the pair *(RNG seed, orientation)*: replay is faithful only when the orientation is reproduced alongside the seed, rosters, and map. A persisted flipped game stores the *actual* sides (its `team_red` is the team that really played red).

**RNG seed**:
A single integer used to initialise the random number generator before one **Round** is simulated, persisted on that round. Reseeding from it reproduces that round's event log exactly, *provided the rosters, map, and **Orientation** are unchanged*. Distinct from an **RNG state**.
_Avoid_: calling the stored `random.getstate()` snapshot a "seed" — that is an **RNG state**

**RNG state**:
The full internal generator snapshot (`random.getstate()` — a version + Mersenne-Twister vector + Gaussian cache). Not what is persisted; the project stores an **RNG seed** instead.

**Master seed**:
The root integer of a **Batch run** from which every per-round **RNG seed** is derived in a fixed order. Random per batch run by default; may be supplied explicitly to make an entire batch reproducible. Not persisted.

**Seed chain**:
The deterministic sequence of per-round **RNG seeds** produced from a **Master seed** — "same master seed ⇒ same chain ⇒ same games."

**Replay**:
Re-running a single persisted **Round** from its stored **RNG seed** to reproduce its exact event log. Faithful only while that round's rosters, map, and **Orientation** are unchanged; the seed captures randomness only, not world state.

**Playback**:
Watching a persisted **Round** unfold over time: a cursor moves through its **Ticks** while each **Side**'s scoreboard, the event feed and the map show the state at that tick. Reads the stored event log only; it never re-runs the **Simulator**.
_Avoid_: calling Playback a **Replay** (a Replay re-simulates from the **RNG seed**), even though LFstats names its equivalent tab "Replay".

**Playback snapshot**:
One player's state at one **Tick** of a **Playback**: score, **Lives**, **Shots**, missiles, **SP**, tags and misses, and whether they are **Down**, eliminated, in rapid fire or arming a **Nuke**. Taken from the after-event values the event log already records, never re-derived from combat rules. A player's last snapshot equals their **Round scoreboard** row.
_Avoid_: frame (a **Tick** is the time unit; a snapshot is the state at one).

**Tag line**:
A short-lived line on a **Playback** map from the player who acted to the player (or base) they acted on, drawn between where both stood at that **Tick** and fading over the next second. Tags, misses, missiles, resupplies and base captures each draw one, told apart by shape and colour.
_Avoid_: shot line, trace (a missed shot is a Tag line too).

**Batch run**:
Simulating the same two **Teams** N times to sample the outcome distribution (win %, score variance); remains a variance sampler — a fresh random **Master seed** per run unless one is supplied. Applies **Side alternation** so per-team aggregates are not biased by map-side advantage; aggregate keys are **team-position keyed** (`red_*` = the team passed as the `team_red` argument, whichever **Side** it played), with a separate side-advantage breakdown for the raw red/blue-side signal.

**Average game**:
A **Batch run** game whose score difference is among the 10 closest to the batch's mean difference. Identified by its *(RNG seed, orientation)* pair, so Save games can **Replay** it as a persisted **Round**.

**Highlight game**:
A **Batch run** game whose score difference is among the 10 furthest from the batch's mean difference: the most lopsided or unusual games. Replayed and persisted the same way as an **Average game**.
_Avoid_: "outlier game" in UI text (the code's `outlier` key is the same thing).

### Async execution

**Job**:
A long-running unit of background work wrapped in async execution machinery so its caller does not block. Submitted via POST (returns a **Job id**), then polled via GET against the **Job id** until the **Job status** is terminal. Four kinds today: a **Batch run job** (simulate N games, surface progressive aggregates from `BatchSimulator.run_incremental`), a **Save-games job** (replay a list of `(seed, flipped)` pairs from a prior Batch run and persist them as `GameRound` rows), a **Play Season job** (run all unplayed Rounds in the next N matchdays of a Season — `N=8` for Two Months, `N=None` for Until End of Season), and a **Play Tournament job** (play every remaining decisive Bracket node of a Tournament to a champion; progress reported by completed Bracket stage). All four share the same per-Job lifecycle (`running` / `complete` / `error`) and the same expiry-asymmetry (`PENDING` after the 1h TTL is indistinguishable from a never-submitted Job id). A **Play Season job** (and a **Play Tournament job**) can additionally be cooperatively **stopped** between fixtures — a `play_cancel` POST sets a DB flag the task checks between Rounds, so it finishes early with the already-played Rounds committed and the Season resumable; this is an early completion, so its **Job status** is `complete` (NOT a new "cancelled" status), distinguished only by an optional `cancelled: true` payload flag (PLAY-01 / ADR-0031). All four execute via Celery: the SPA POSTs `/api/simulate-batch/`, `/api/simulate-batch/<job_id>/save/`, `/api/seasons/<id>/play-two-months/`, `/api/seasons/<id>/play-until-end/`, and `/api/tournaments/<id>/play-all/`, which all enqueue Celery tasks and return a Job id. Backed by **Celery + Redis** in production; tests run the task synchronously via `CELERY_TASK_ALWAYS_EAGER = True`.
_Avoid_: calling an in-process thread driving any of the above flows a "Job" (pre-API-03 SIM-10 used `_BATCH_JOBS` / `_SAVE_JOBS` for in-process dicts; both patterns are retired by API-03 and the term is now formalised on Celery); calling a single foreground **Round** persistence call a "Job" (that is `simulate_match` / `simulate_single_round_detailed`, transactional inline work).

**Job id**:
The opaque string returned by the POST endpoint and used to poll a **Job**'s status. A Celery task id (UUID) in production; the same string lives in the URL of `GET /api/simulate-batch/<job_id>/`. Expires from the result backend after **1 hour** (`CELERY_RESULT_EXPIRES = 3600`); polling an expired Job id resolves to **Job status** `running` (the Celery `PENDING` fallback for unknown ids — indistinguishable from "never submitted").
A Job id is a **capability token**, not an owned row: it carries no **Account**, and any authenticated Account holding the id may poll it. Ownership is enforced on the *inputs* instead — the Teams a Job is launched against must be the Account's own (or **Unmanaged**).
_Avoid_: deriving a Job id from inputs (it is random); persisting one (it is ephemeral, lost on backend expiry); treating a Job as an **Ownership root** (there is no row to scope — a foreign Job id is not a 404 case).

**Job status**:
One of `running` | `complete` | `error`. The canonical surface across both the UI polling JSON and the REST polling JSON. **Mapped from Celery's native task states at the view boundary**: `PENDING` / `STARTED` / `PROGRESS` → `running`; `SUCCESS` → `complete`; `FAILURE` / `REVOKED` → `error`. The mapped vocabulary predates API-03 (SIM-10's `_BATCH_JOBS` dict used the same three values) and is preserved deliberately so the existing polling UI JS keeps working unchanged.
_Avoid_: exposing raw Celery states (`PENDING`, `SUCCESS`, …) in the polling JSON — the mapped values are the public contract.

**Active play run**:
The one play **Job** a **Season** may have in flight at a time (a Play Season, Play Playoffs, or Member-night job, including the rest-of-week run started by **One Week (Live)**). While a Season has an Active play run, every play action on it is refused, whether it would run in the foreground or the background. A run stops being active when its Job ends or is **stopped**. Its **Job id** remains a capability token for polling (ADR-0040).
_Avoid_: "running job" when the Job's Celery status is meant. A Job's status can read `running` after its result expires, but the Season no longer has an Active play run.

**Displayed Season**:
The one **Season** of a **League** that the League's screens and play controls show and advance: the newest Season not yet completed (draft or active), else the latest completed one. Every play action applies to the Displayed Season.
_Avoid_: "current Season" (a League may hold a draft and a completed Season with no active one); assuming it is always the newest row.

### Analytics and review

**Round scoreboard**:
The per-player table rendered by both the SPA **Round** detail page (`/rounds/:id`) and the **Round report** PDF (RV-03), and served by the REST Round detail (ANG-06d). A frozen flat-dict shape (28 keys: identity + survival + scoring + resources + combat extras + support + display-arithmetic helpers) materialised view-side from each `PlayerRoundState` row by `matches/views.py::_player_row`, then handed to the pure aggregation module `matches/round_summary.py` (`team_totals`, `survivor_count`, `team_eliminated`). The PDF deliberately renders a 14-key subset of the same dict; the HTML renders 27 of the 28 keys; the dict is the single source of truth so the two surfaces cannot drift. Distinct from a **Round report** (the PDF *artifact*) and from a **Highlight** (the events-page reel) — Round scoreboard is the per-player table shape both surfaces share, not a render target. The seam contract pins the key set against the temptation to keep two shapes ([`.claude/worktrees/round-analytics-seam-contract.md`](.claude/worktrees/round-analytics-seam-contract.md)).
_Avoid_: reading Round scoreboard as a synonym for **Round report** (the report is the PDF; the scoreboard is the dict-shaped table both HTML and PDF render); keeping a parallel ORM-row render path on either surface — the PDF and HTML must consume the same view-built dict so drift is structurally impossible.

**Event log**:
The chronological record of every event in one **Round**, movement included: who acted, on whom, at which **Tick**, for how many points. It is also the name of the screen that shows that record; the scrolling list on that screen is its "timeline". Distinct from a **Highlight** (a few flagged moments picked out of the event log) and from the **Round scoreboard** (per-player totals, not individual events).
_Avoid_: "kill feed" (a dropped subset of the event log; "kill" is an avoid-word); reading "timeline" as anything but the list on the Event log screen.

**Event group**:
One of the nine named sets of event types that the **Event log** filters and colours by: Tag, Elimination, Miss, Special, Missile, Locking, Resupply, Base, Movement (which holds the opening **Spawn cell** rows). Every event type belongs to exactly one group. For example, Resupply covers ammo and lives resupplies, combo resupplies and Medic resets, and Elimination covers a **team Elimination** too.
_Avoid_: reading a group name as a single event type (Resupply is four types).

**Chart overlay**:
A vertical marker on the over-time charts of one player's page for a **Round** (shots, lives, points and **SP**), drawn at the **Tick** of one notable event. Four kinds: an **Elimination** (labelled with the eliminated player), a **Special** activation, a **Nuke** detonation (both labelled with the acting player) and a **Medic hit** the player landed (unlabelled). A detonation is shown as a Nuke, never also as a Special.
_Avoid_: reading a chart overlay as a **Highlight** (Highlights are a separate, stored list); "Specials" overlay meaning **SP** (it marks Special activations, not the charge resource).

**Medic hit**:
A **Tag** a player lands on an enemy **Medic**. A missile is not one.
_Avoid_: reading it as a hit the Medic lands.

**Player track**:
One player's **Round** as a single stacked chart: events, score, **Shots**, **Lives**, **SP** and activity on one shared clock, with the time they were **Down** shaded. Opened from their **Round scoreboard** row.
_Avoid_: calling it the player's "timeline" (that is the list on the **Event log** screen).

**Momentum**:
Which **Side** was outscoring the other around each moment of a **Round**: red's points minus blue's, nearby seconds counting most and nothing beyond a minute. Not the score difference, which adds up from the start of the Round.
_Avoid_: reading Momentum as a win probability or as lfstats' own momentum figure.

**Highlight**:
An auto-flagged notable moment in a **Round**, surfaced on the events-page "Highlights" tab and persisted on `GameRound.highlights_json` at round completion. Six kinds: a **Nuke** detonation, a **Nuke cancellation**, the round's first **Elimination**, a **team Elimination** (a whole **Team** wiped out — the 10,000-point-bonus moment), the single largest 30-second **scoring burst** (the 60-tick window in which **one Team** scored the most points), and a **Medic reset chain** (a Medic re-**Down**ed before recovering). Each Highlight carries its tick (for `÷2`-to-mm:ss display) and the players/team involved. **Base captures are deliberately *not* a Highlight kind** — they are routine, frequent point-grabs (a dozen-plus per round), so they live in the events-log timeline (filterable by the "Base Capture" type) rather than the highlight reel; their points still count toward the **scoring burst**.
_Avoid_: reading "point swing" as a lead/differential change — it is the gross single-team scoring burst; expecting a per-base-capture Highlight — base captures are surfaced only in the event log.

**Medic reset chain**:
A **Medic** that is **Down**ed **two or more times in one unbroken recovery chain** — re-Downed while still in the **Respawn cooldown** (tagged in the **Reset window**), before ever returning to fully active. The "spawn-camped medic" moment. The chain count is per-recovery: it resets to zero the moment the Medic returns to fully active, so a Medic Downed twice across the round with a full recovery between is **not** a reset chain. Server-detected at the life-loss chokepoint and emitted as a discrete `GameEvent` so the **Highlight** builder reads it single-source (never reconstructed from tag/elimination rows).
_Avoid_: counting the Medic's round-cumulative `times_tagged_in_reset_window` as a reset chain — the chain is one unbroken recovery, not a round total.

**Scoring burst**:
The 30-second (60-tick) sliding window in which a **single Team** scored the most cumulative points — the measure behind the "largest 30-second point swing" **Highlight**. Gross single-team points, *not* a change in the red−blue lead (a deliberate RV-02 choice: a burst is the biggest scoring run, not a momentum reversal). **Base awards** count toward it, and a burst whose window holds any says so in its label ("12,312 pts in 30s (12,012 from base awards)", IMPORT-09), since an early wipe usually puts the burst on them.

**Base award**:
An uncaptured base given to each surviving player of a **Team** when the other Team is wiped out early: +1,001 points per base (neutral and opposing), no **SP**, logged as a `base_capture` event with metadata `"awarded": true` ("X awarded opposing base"). The simulator's `award_bases` and an Imported Round's TDF code `0B03` both write it. Not the 10,000-point elimination bonus, which is on the **Match** and never on an event.
_Avoid_: calling the award total "the elimination bonus"; reading an award as a capture by shooting.

**Tag ratio**:
A **Player**'s career **Tag**-balance summary: `sum(tags_made) / max(sum(times_tagged), 1)` aggregated across every **Round** the Player appeared in. The career-page analogue of the colloquial "K/D ratio" — "kill" is not domain language here, so the label is **Tag ratio**. Symmetric (Tags landed vs Tags taken), drawn from two stored `PlayerRoundState` counters, and combines cleanly across rounds as sum/sum (not a mean of per-round ratios, which would over-weight low-volume rounds).
_Avoid_: "K/D ratio" / "kill/death" (no domain "kill"); a mean of per-round `tags_made/times_tagged` ratios (correct form is sum-of-numerators over sum-of-denominators).

**Role benchmark**:
The role-conditional distribution of a **Stat** across **Players**, used to answer "how does this Medic's avg points compare to other Medics?" — the HX-02 surface. One population per (**Role**, stat) pair; each data point is one **Player**'s career-average for that stat *when playing that Role* (per-player aggregation, **not** per-round samples — a player with 80 Heavy rounds contributes one data point, same as a player with 5). Only players with ≥ `min_rounds` in the **Role** are included (`min_rounds` is user-configurable on the page, default 5; the threshold filters both the population and the per-player percentile eligibility, so a player below threshold sees their stats but not a delta/percentile). The benchmark surfaces both **mean** and **median** with user-toggleable display; counter-like stats (points_scored, tags_made, …) aggregate as per-round mean over the player's role-rounds, ratio-like stats (accuracy, Tag ratio) aggregate as sum/sum per the **Tag ratio** precedent.
_Avoid_: building the benchmark population from per-round `PlayerRoundState` rows (would over-weight prolific players — each player gets exactly one data point); using "league average" as a synonym (league-wide ignores the **Role** split that the term explicitly fixes).

**Percentile rank**:
The position of a **Player**'s career-average in the **Role benchmark** population for one stat, by the **nearest-rank** convention — `floor(rank / n × 100)` where `rank` is the 1-based ascending position of the player's value in the sorted sample list (the subject's own value counts). Integer 0–100. Pure stdlib (`bisect.bisect_left` on a cached sorted-sample list), deterministic across Python versions, and trivial to assert in tests with hand-computed values. Distinct from the linear-interpolation convention used by `numpy.percentile` / `statistics.quantiles` — the project uses nearest-rank everywhere a percentile is displayed.
_Avoid_: linear-interpolation percentiles (float-precision drift in tests); reading "85th percentile" as "beat 85% of role-mates" (the subject's own value counts, so the player at the maximum is at 100, not at `(n-1)/n × 100`).

**Head-to-head record**:
The aggregated history between two **Teams** — the HX-03 surface at `/teams/head-to-head` in the SPA. Spans **both** every **Match** whose `{team_red, team_blue} == {team_a, team_b}` **and** every standalone **Round** (no `Match` parent) between them; the two corpora drive two distinct records on the page. **Match record** = W/L/T from `Match.winner` over the H2H Matches only. **Round record** = W/L/T per **Round** over the unified basket (the 2 Rounds of each H2H Match + every standalone H2H Round); a Round's winner is the higher-scoring side, equal scores are a tie. **Side-agnostic Team-id overlap** (the RV-01 precedent — orientation-independent): a Team that played red in one game and blue in another still pairs by Team id, not by **Side**. **Avg score margin** = mean of `(team_a_score − team_b_score)` per **Round** across the unified basket, signed from team_a's perspective. **Avg survivors** = per-team mean of `count(PlayerRoundState.final_lives > 0)` per Round (two numbers — team_a's avg, team_b's avg). **Most impactful player** = cumulative `get_mvp` across every H2H Round each player appeared in, reported one per team (the role-weighted **MVP score** prevents the points-scored Commander bias). A `?provenance=all|real|sim` query param (default `all`) filters by `GameRound.is_simulated` so the surface is forward-compatible with the post-IMPORT-01 **Actual game log** corpus. Distinct from a **Player head-to-head record** (HX-04), which fixes two **Players** rather than two Teams and gates on per-Round opposite-team membership.
_Avoid_: building the Match record over standalone Rounds (standalone Rounds have no `Match.winner`); using **Side** (red/blue) to pair the two teams — pair by Team id; absolute (unsigned) margin (it drops the directional signal the signed-from-team_a view exposes); points-scored (instead of MVP) for "most impactful" — it biases toward the Commander role.

**Player head-to-head record**:
The aggregated direct-rivalry history between two **Players** when they appeared on opposite teams — the HX-04 surface at `/players/head-to-head` in the SPA. Distinct from a **Head-to-head record** (HX-03), which is between two **Teams**: a Player head-to-head is a per-**Round** view gated by **opposite-team membership**, not Team-id pairing. **Corpus** = every **Round** in which both Players appeared with different `PlayerRoundState.team_color`; same-team Rounds (where both Players were on the same `team_color`) are **excluded entirely** (no "same-team" count, no fallback display) — the relationship being measured only exists when they are facing each other. **Round record** = per-Round W/L/T from player_a's team's perspective (the team player_a sat on for that Round). **Avg score margin** = mean of `(player_a_team_score − player_b_team_score)` per Round, signed from player_a's perspective. **Avg tags vs tagged** = two per-Round means: `mean(GameEvent.objects.filter(actor=player_a, target=player_b, event_type="tag"))` per Round, and the symmetric `player_b → player_a` mean (one number per direction, two together). A **`?role=<role>`** query param (default *any*) filters the corpus to Rounds where **both** Players played that **Role** — the "both" semantic is intentional (the page is about how this matchup plays out at a specific role pairing); since a Round binds each Player to one Role each, "Alice as Commander vs Bob as Heavy" is a different question that the v1 dropdown does not answer (deferred to a future per-Player-role-pair filter if needed). `?provenance` and `?from`/`?to` mirror the **Head-to-head record** filters exactly. The surface ships the same chart pair (margin over time + cumulative W/L), a per-Round detail list, a per-`Role` breakdown, and a per-`Arena map` breakdown.
_Avoid_: counting same-team Rounds in the basket (the "opposite teams" gate is the defining property — including them mixes two different relationships); deriving the per-Round tag counts from `PlayerRoundState.tags_made` (that counter aggregates Tags against **all** enemies; the directional A→B / B→A split lives on `GameEvent.actor`/`target`); using `Player.preferred_roles` for the `?role` filter (that is the player's **profile** preference, not the **Role** they played that Round — filter on `PlayerRoundState.role`); pairing two Players by their respective **Team** (a Player may have switched teams between Rounds, and same-Team Rounds are excluded anyway by the opposite-team gate, not by Team id).

**Team match history**:
Every **Match** and standalone **Round** a **Team** has played, on either **Side**, in any context: the league-agnostic per-Team history. It shows Match and Round W/L/T, a per-**Role** roster breakdown, the Team's opponents (each a way into the **Head-to-head record**), and the game lists. A **scope** narrows it to free-form games (Matches outside any **Tournament**, plus standalone Rounds) or to one Tournament's Matches; with no scope chosen, every scope applies. A **Mercenary** is a Player who appeared for the Team without being on its roster. Distinct from a League's **Team History** screen, which is pinned to one **League**.
_Avoid_: "match history" for the global Matches list (that lists every Match, not one Team's); counting another **Account**'s games (only games the Account owns are included).

**Statistical feat**:
A single (**Player**, **Round**) performance notable enough to list on the Statistical Feats screen — the reference product's "single-game feats" analogue (LG-06e). A (Player, Round) qualifies either by **crossing a per-game bar** for a tracked feat (a triple-**Nuke** game, a **Medic** shutout, a perfect-accuracy **Heavy** round, or a high single-game count of **Tags** / points / **MVP** / resupplies / **Missiles**) **or** by being a **Season-best** — the single highest MVP / points / Tags performance in scope, always listed even when it crosses no bar and tagged "season best". Each qualifying row shows that Round's box-score line (the same per-player stat set as the **Round scoreboard**) plus the opposing **Team**, the row's per-**Round** result (W/L/T — the single Round's higher-scoring side, *not* the **Match** outcome), and its **Season**, deep-linking to the **Round**. One row per qualifying (Player, Round); a single Round can carry several feat badges for the same player. A **comeback win** (a **Team** that won the **Match** after trailing in round 1) is a *team* event, not a per-player feat — it is surfaced in a separate "Team feats" section, not in the per-player feed.
_Avoid_: the pre-LG-06e "category best" model (one row = the single best of each feat kind, superseded by this per-game feed); reading the per-**Round** **Result** as the **Match** outcome; listing a standalone **Round** (the feed is **Season**-scoped via the Round's `Match.season`).

**Calibration harness**:
The tool that simulates imported **Players** and compares what they do in the **Simulator** with what they really recorded in LFstats, per **Role** and per metric (LFS-01). It tunes the import's numbers on the **Training set** and checks them once on the **Test set**.
_Avoid_: "Score Calibration" (CAL-01's re-baseline of the scores, a different task).

**Training set**:
The real LFstats games the **Calibration harness** tunes against: every SM5 game in the last two years, minus the **Test set**. Only per-player, per-**Role** averages are kept from it.
_Avoid_: tuning against any game in the **Test set**.

**Test set**:
The real games held back to check whether the tuned numbers reproduce real results: Internationals 2026, hosted at Syracuse. Each game is replayed with its real lineup and Roles, and the outcome is compared game by game.
_Avoid_: choosing or adjusting any number by looking at the Test set.

### Accounts and ownership

**Account**:
A registered human identity that logs in — `accounts.User`, a custom `AbstractUser` with a unique `email` as `USERNAME_FIELD` (UX-01), and an optional **Username** for its public name (UX-03). Self-registration is invite-only (an **Invite**: a code created in Django Admin, single-use by default, optionally with several uses, an expiry, or a lock to one email); account removal is a Django Admin action.
_Avoid_: calling an Account an **Owner** (the **Owner** is the fictional boss who judges the **Manager**, never a login); using "user" as a domain noun where the **Manager** relationship is meant.

**Linked identity**:
A Discord, Google or Steam account attached to an **Account** (`accounts.LinkedIdentity`, UX-03, [ADR-0052](docs/adr/0052-linked-identities-custom-oauth-and-openid-flow.md)). An Account has at most one per provider, and each one belongs to one Account. It can sign that Account in. Signing in with an identity no Account has linked starts sign-up through the provider, which still needs an **Invite**. It stores no provider tokens.
_Avoid_: "social account", "connection", "OAuth account"; matching an identity to an Account by email.

**Username**:
An **Account**'s public name (`User.username`, UX-03). It is 3 to 30 letters, digits, `_` or `-`, and unique regardless of case. The header shows it in place of the email. It never signs anyone in: email does. Accounts made before UX-03 may have none.
_Avoid_: using it as a login; "handle", "nickname"; confusing it with a **Linked identity**'s `display_name`, which is the provider's own name for the person.

**Desktop App**:
A downloadable build of the app that runs on one person's machine, for one **Account**, with no hosted server — the single-player modes only. The opposite of the **Hosted** deploy.
_Avoid_: "standalone", "offline", "exe" (say Desktop App); "standalone" already means a **Single Round** in older docs.

**Desktop build**:
The zipped one-folder PyInstaller output of the **Desktop App** (`LaserforceSimulator-windows-x64.zip`), built and smoke-tested by CI on every PR and push. The **Latest desktop build** is the one on the rolling `desktop-latest` GitHub pre-release, replaced on every push to `main` whose CI passed; a `v*` tag publishes a numbered Release instead (DESK-02). Each Desktop build carries a record of which build it is: its version (on a **Release**), its channel (release, latest, or dev for a local build), its commit and its build date (DESK-04).
_Avoid_: "the exe", "installer" (it is a zip, not an installer), "nightly" (it is per merge, not per night).

**Release**:
A numbered **Desktop build** (`v0.1.0`), published from a plain `vX.Y.Z` tag; the public download. Any other tag publishes as a pre-release and is not a Release.
_Avoid_: "stable", "version build"; "release" for the rolling **Latest desktop build**.

**Update notice**:
The banner the **Desktop App** shows when a newer build of its own channel exists — a newer **Release** for a Release, a newer **Latest desktop build** for a Latest one. It links to the download; it updates nothing itself.
_Avoid_: "update" alone, "auto-update" (there is no updater).

**Launch code**:
A single-use secret the **Desktop App** mints each time it starts and opens the **App window** (or the browser) with; spending it signs that page in as the **Local Account**. There is no password sign-in in the Desktop App.
_Avoid_: "token" (the JWT access and refresh tokens are different things), "magic link".

**App window**:
The **Desktop App**'s own native window (pywebview over WebView2), where the SPA runs by default; closing it quits the Desktop App. When it cannot start, the Desktop App opens the default browser instead (DESK-03).
_Avoid_: "webview" (the library, not the thing a person sees), "popup".

**Local Account**:
The one **Account** a **Desktop App** has, created on first launch; it has no usable password and every row the Desktop App makes belongs to it.
_Avoid_: "desktop user", "default user".

**Hosted**:
The deploy that serves many **Accounts** from a server — the self-host stack (the canonical one), or optionally Fly.io — as opposed to the **Desktop App**.
_Avoid_: "online version", "web version" (the Desktop App also renders in a browser).

**Ownership root**:
One of the five row kinds that carry a `manager` FK directly — **Team**, **League**, **Tournament**, a sandbox **Match** (`season IS NULL`) and a standalone **Round** (`GameRound.match IS NULL`). The rule is *a row is a root exactly when its parent FK is null*. Every other row derives its **Manager** by traversing its non-null parent FK (**Player** → Team; **Season** / **Conference** / **Season phase** → League; **Bracket node** / **Series** / participants → Tournament; **Round** → Match; **Player round state** / **Game event** → Round → Match). **Arena map** is deliberately *not* an Ownership root — it is shared reference data, because `is_default`, **Map pools** and **Map mode** rotations reference maps across League boundaries.
_Avoid_: adding a `manager` column to a derived row (there is exactly one FK per aggregate); treating an **Arena map** as owned content.

**Unmanaged row**:
An **Ownership root** whose `manager` is NULL — a row created outside a request (a test fixture, `score_averages`, or a database migrated before any **Account** existed), or a legacy row not yet claimed. Readable *and* writable by any authenticated Account, and listed to all of them; the `claim_unmanaged` management command stamps every Unmanaged row to a named Account.
_Avoid_: reading NULL as "public but read-only" (an Unmanaged row is fully writable) or as "hidden until claimed" (Unmanaged rows are listed).

**Self-insert**:
The one **Player** an **Account** has chosen to represent itself — what the person behind the login believes their own **Stats** are, or aspires to. It is an ordinary Player that already exists on a **Team** whose **Manager** is that Account — an **Unmanaged** Team's Players are not eligible until claimed; choosing it is a *link*, not a copy or a move. Linking never places the Player on a Team, enrols it anywhere or changes how it is simulated, and an Account has at most one Self-insert while a Player is the Self-insert of at most one Account. If the Player's Team is deleted, the Account simply has no Self-insert.
_Avoid_: treating the Self-insert as a separate kind of profile or a team-less Player (it is a normal Player on a normal Team); expecting linking to add the Player to a roster.

**League visibility**:
A per-**League** `closed` / `open` setting, `closed` by default — the forward-compatible marker for who may join a League once League membership exists. Shipped **dormant** by UX-01 (a column plus a create-League control, no read path), on the LG-02-Part2b `schedule_format` / LG-02-Part2c-3b `tournament_mode` dormant-column precedent.
_Avoid_: reading League visibility as a *read* permission (cross-Account reads are refused outright regardless of it); expecting it to gate anything before the membership slice lands.

### League and seasons

**League**:
The persistent container that owns one or more **Seasons** — the user-facing "competition" in **single-player league mode**. A League has a name, a `mode` (`sandbox` for the existing pre-LG-01 flows / `league` for the new single-player surface / `multiplayer` reserved for deferred Phase 6 work), a state (`active` / `archived`), and a chain of Seasons (Season FK → League). Persistent across cycles: when a Season completes, the next Season inside the *same* League inherits the team list (the seed of multi-season continuity — manager identity is layered on top in CAR-01). A **Team** is **not** owned by a League — Teams stay global so the existing sandbox flows (LG-00 generation, LG-00b roster import, per-team pages) keep working unchanged; a Team can be enrolled in multiple Leagues' Seasons simultaneously, with enrollment tracked on each Season's M2M. Owner / per-User scoping is **deferred to UX-01 + CAR-01** (there is no User model yet); for now Leagues are global.
_Avoid_: treating a League as a single competition (it is the *chain* — one League may span many Seasons across many years); treating a League as the unit that owns Teams (Teams are global, enrollment lives on the Season's M2M); equating League with **Tournament** (LG-02 Part 1 — a Tournament is a standalone *sandbox-mode* bracketed competition with its own Teams, neither a League nor owned by one; Part 2 will later let a Season embed a Tournament block).

**League template**:
A named, server-side bundle of create-League configuration (CRE-01) — the ZenGM "game type" analogue. The create-League landing (`/leagues/new`) is a **template chooser**: pick one named template (e.g. *4-Team Quick*, *8-Team Career*) and one click creates the **League** + draft **Season** with the template's baked-in field bundle (team count, the **Season phase** composition wire tokens, finance flags, stat distribution). Templates are a **hardcoded constants table** (`LEAGUE_TEMPLATES`), **not** user-savable — each resolves to the same field values the **Advanced** create form (`/leagues/new/advanced`) accepts, so template creation reuses the existing create path verbatim with no new creation logic. The Advanced form remains the full-control surface for power users.
_Avoid_: confusing a **League template** with `Tournament.team_assembly == "preset"` (an unrelated term — "preset" there means a Tournament built from *pre-existing enrolled Teams* rather than a drawn player pool); treating a template as a persisted/user-editable record (it is a code constant, resolved at create time and never stored as such — the created League/Season carry no back-reference to the template that made them); calling the chooser a "preset" picker (it is the **template** chooser, distinct from the `team_assembly` "preset" flavour).

**League difficulty**:
A create-time choice (CRE-01, **Easy** / **Medium** / **Hard**) that selects which generated **Team** becomes the manager's **`current_team`** — *selection-based*, not a generation handicap. The N teams' stat distribution is set by **League spread** (CRE-02 — **Even** by default, i.e. all N teams from the same distribution, pre-CRE-02 behaviour); the teams are then ranked by mean active-roster **Overall rating** descending (`team_id` ascending tiebreak — the same ranking FIN-03 budget-seeding and `default_seed_order` use), and the manager is assigned **Easy → rank 0 (strongest)**, **Medium → rank `N//2` (middle)**, **Hard → rank N−1 (weakest)**. This **supersedes** the CAR-01 "alphabetical-first auto-pick": the auto-pick is now the difficulty-ranked team (default Medium). The optional `manager_team_name` (CAR-01) then *renames the difficulty-picked team* — difficulty chooses the team, the name renames it, and the two compose. Difficulty is an independent per-create choice, **not** baked into a **League template**.
_Avoid_: reading Difficulty as a stat handicap on the manager's roster (the *generation*-side complement is **League spread** (CRE-02), a separate and independent choice; Difficulty only re-picks WHICH of the generated teams the manager gets, so at the default **Even** spread Easy↔Hard differ only by the modest ~4-point noise among equally-generated teams); treating Difficulty as part of the template config (it is chosen alongside the template, never inside it).

**League spread**:
A create-time choice (CRE-02, **Even** / **Tiered** / **Steep**) that sets how *unequal* the generated field is — the *generation-based* complement to the *selection-based* **League difficulty**. Instead of drawing all N **Teams** from one stat distribution, each team `i` (0-based, in generation order) is drawn from its own **tier mean** on a linear, mean-preserving ramp — `tier_mean(i) = mean + Δ − 2Δ·i/(N−1)`, clamped to `[0, 100]` — with Δ = **0** (Even; byte-identical to pre-CRE-02 generation, and the default), **8** (Tiered) or **16** (Steep). Because the ramp is symmetric about `mean`, the **League**'s average talent is unchanged at every spread — no simulated-scoring drift, nothing for **Score Calibration** to re-baseline. (The clamp is applied *after* the ramp, so mean-preservation holds only where the ramp stays inside `[0, 100]`; at an extreme `mean` the clamped end flattens and the average is pulled toward the middle.) The ramp gives a League a real preseason favourite / wooden-spoon structure: at `std_dev=15` a Team's mean active-roster **Overall rating** has SD ≈ 1.4 (it averages 114 i.i.d. stat draws), so the expected best-to-worst gap in an 8-team League is only ~4 points at Even, versus ~16 at Tiered and ~32 at Steep. The tier ramp is a **generation input only** — nothing records which tier a Team was drawn from, so after generation the League still has exactly **one** ordering: the measured strength rank (mean active-roster **Overall rating** DESC, `team_id` ASC). **League difficulty**'s manager pick is therefore unchanged and reads that same measured rank; the spread simply makes Easy↔Hard a genuinely different roster relative to the field rather than a coin-flip among equals. Transient — consumed at create time, no `League` field and no migration (the CRE-01 Difficulty precedent). Unlike **League difficulty**, the selector lives on the **Advanced** create form ONLY: the one-click **League template** chooser always creates an **Even** League. Applies to the N competitive Teams only; the League's free-agent pool is still drawn at the flat `mean`.
_Avoid_: treating the tier a Team was drawn from as a persisted or queryable *projected finishing order* (it is never stored, and RNG means the measured rank will disagree with it for some Teams — the measured rank is the only ordering the domain recognises); confusing **League spread** (how unequal the field is — *generation*, Advanced form only) with **League difficulty** (which Team of that field you manage — *selection*, on both create surfaces), or with `std_dev` (spread *within* a roster, not *between* Teams); expecting the spread to re-apply at the `next_season` rollover (it is create-time only — **LG-04 development** drives Team strength thereafter) or to reach the free-agent pool.

**Season**:
One cycle within a **League** — the bounded competition that produces a **Standings** table from its completed **Matches**. Has a name, start/end dates, a FK to its **League**, an M2M of enrolled **Teams** (the active roster for *this* cycle), a state (`draft` / `active` / `completed`), and a `schedule_format` enum (v1 only ships `single_round_robin`; the field is extensible for future formats). A **Match** is attached to at most one Season via a nullable FK; standalone **Rounds** (no `Match` parent) are **not** part of Season standings. Pre-LG-01 Matches stay `season=NULL` ([ADR-0004](docs/adr/0004-simulation-data-is-disposable.md) disposable-data precedent — no backfill).
**The scheduling unit is the Round, not the Match** — the two **Rounds** of one **Match** are scheduled separately in time (round 1 early in the Season, round 2 later) so the team roster can change between them; the per-Match colour swap (`team_red` plays red in round 1, blue in round 2) is preserved verbatim from `BatchSimulator.simulate_match`. A Match is therefore **partial-completable**: `is_completed=True` is set only after the second Round persists; round 1 alone leaves the Match with `*_round1_*` populated and `is_completed=False`. The schedule itself is **computed on demand** (no `ScheduleEntry` rows pre-created — pure module `matches/schedule_generator.py` returns the fixture list deterministically from the enrolled team ids + format); Match rows are find-or-created at "Play Round" time, keyed Side-agnostically by `(season_id, frozenset({team_red_id, team_blue_id}))`. New simulator entry point `BatchSimulator.simulate_scheduled_round(season, team_a, team_b, round_number, *, arena_map=None) -> GameRound` (`@transaction.atomic`) runs **one** Round of an existing-or-created Match and is the sole writer for Season Matches; the existing `simulate_match` stays as the sandbox-Match entry point (sandbox Matches have `season=NULL`).
_Avoid_: counting standalone Rounds toward Standings; treating Season as a tournament (Tournament is LG-02 — bracketed, advancement; Season is a flat league with cumulative standings); treating Season as the persistent container (Season is one cycle; the persistent container is the **League**); using `simulate_match` for a Season Match (it would run both Rounds atomically, defeating the round-keyed scheduling); pre-creating `Match` rows at Season activation (Match rows are find-or-created at "Play Round" time — the schedule itself is recomputed each render).

**Season phase**:
One ordered unit of a **Season**'s structure — the composable building block (LG-02-Part2) that generalises the previously-implicit "a Season *is* a single **round-robin**" assumption into an **ordered list of typed phases**. Persisted as `SeasonPhase` (FK → **Season**, a 1-based `ordinal` for ordering, a `phase_type` enum). The **LG-02-Part2 grill (2026-06-04)** resolved that this phase model **is** the LG-06 phased-lifecycle model — off-season / regular / tournament are *phase types*, not a parallel abstraction. Phase types: **`round_robin`** (the existing `single_round_robin` fixture run via `generate_schedule` — the only type built in the **Part2a foundation slice**); **`tournament`** (a future type — an embedded **Tournament** held via a one-directional `SeasonPhase → Tournament` FK, so the Tournament stays season-agnostic per [ADR-0019](docs/adr/0019-tournament-bracket-model.md) and the *phase* points at it, lazily built on phase activation à la the RR→DE deferred build); and **`member_night`** (a future type — deferred to its own sandbox grill, see PLAN.md). A `tournament` phase comes in **two flavours by Season role** (the seeding distinction resolved in the **LG-02-Part2b grill (2026-06-05)**): a **season-ending tournament** (the playoff / canonical closer) is **seeded from the *preceding* phase's Standings** and therefore *requires* a preceding fixture-producing phase; a **mid-season tournament** needs **no preceding Standings** — it is seeded by *expected team strength* (**strength**), by a *random seed* of the preset teams (**unseeded**), or drawn from a *player pool* into a balanced RR→double-elim mini-tournament (**random draw**, reusing the LG-02x-1 `team_assembly` machinery) — and may sit anywhere in the order, including first. The **strength** and **unseeded** mid-season tournaments now BUILD (**LG-02-Part2c-3c**); the **random draw** mid-season build remains **deferred**. The per-phase field that captures this is **`SeasonPhase.tournament_mode`** (LG-02-Part2c-3b) — a `CharField` ∈ {`standings` (season-ending), `strength`, `unseeded`, `random_draw` (the three mid-season)}, `default="standings"`; **`unseeded` ≠ `random_draw`**: unseeded randomly seeds the season's *existing preset teams*, random_draw builds *fresh balanced teams from a pool*; Part2b's composer captures only ordered phase *types* and flags every `tournament` block "build coming in a later release". **Part2c-1** builds the **season-ending playoff** (a standings-seeded single-elimination `Tournament` auto-built the moment the round-robin completes, draining to the Season champion) and enforces its structural requirement at compose time (a `tournament` phase requires a preceding `round_robin` phase); the **`tournament_mode` field + its compose-time validity rule** (the `standings` mode requires a preceding `round_robin` phase) land in **Part2c-3b** as a **dormant** field (declared-but-inert — only `standings` has build behaviour, mirroring `member_night`); the **mid-season behaviour** (relaxing the preceding-RR compose guard for non-`standings` modes + the differential strength/unseeded build) lands in **Part2c-3c** (the `random_draw` build still deferred). Read-path contract: the play loop / **Standings** / Season completion read the Season's ordered phases, **not** `Season.schedule_format`; a Season with **zero** persisted phases falls back to an **implicit single `round_robin` phase** (today's exact behaviour — **no backfill, no `RunPython`**, the [ADR-0004](docs/adr/0004-simulation-data-is-disposable.md) disposable-data precedent). A new Season's phases are created explicitly at create time: at **create-League** the composer writes the ordered phase list (an empty composer defaults to one `round_robin` phase, Part2a-equivalent); at **next-Season** `next_season` **carries the previous Season's composition forward** by copying its live `phases` rows (`tournament` FK reset to NULL — the build is Part2c), mirroring the existing team-id / map-pool carry-forward. `Season.schedule_format` stays as the legacy per-Season format: **Part2b** adds a per-phase `schedule_format` **dormant column** (written at create, copied from the Season value) but the read-path chokepoint still reads `Season.schedule_format`; wiring the chokepoint to `phase.schedule_format` lands in a later slice alongside the first alternative format. Part2b also lands the **composer UI** (writes multiple ordered phases — `round_robin` + `tournament` blocks only, `member_night` "coming soon") and the **NULL `SeasonPhase → Tournament` FK column** (the build / seed / hand-off is Part2c); the Part2b read-path plays the **first `round_robin` phase** only, leaving every other phase persisted-but-dormant until Part2c. **Part2c-2** makes a **multi-round-robin** Season actually *played*: the read-path now plays **all `round_robin` phases in sequence** (RR1 fully before RR2 opens, then an OPTIONAL trailing `tournament` playoff), **Standings stay cumulative across every RR phase** (the whole-Season completed-Match corpus is unchanged), and each RR phase's **Matchday** numbering is offset into one Season-global continuous calendar (see **Matchday**). A **Match** now carries an **owning `season_phase`** (RR Matches gain `season_phase=<rr phase>` *in addition to* `season=<season>`, so identical pairings in different RR phases are distinct Matches and per-phase RR completion can be scoped); **tournament / playoff Matches stay `season_phase=NULL`** (and `season=NULL`), and legacy phase-less Seasons keep `season_phase=NULL` — byte-identical. **Part2c-3a** wires the Part2b per-phase `schedule_format` column end-to-end with the first alternative format: a `round_robin` phase carrying `schedule_format="double_round_robin"` plays **every pair twice within the one phase** (two distinct **Matches** per pairing, discriminated by `Match.leg`), on the same sequential Season-global **Matchday** calendar — `single_round_robin` phases stay `leg=1`, byte-identical. **Part2c-3c** makes a **mid-season `tournament` phase** (one sitting between two `round_robin` phases, or first — not the season closer) actually BUILD for the **strength** and **unseeded** modes (the `random_draw` mid-season build is still **deferred**): the preceding-RR compose rule is relaxed so it constrains the **`standings`** mode only (a strength/unseeded tournament may sit anywhere, including first), and the bracket is seeded by *expected team strength* or a *random shuffle* of the season's preset teams rather than from Standings. A first-phase mid-season tournament is built the moment the Season activates; a between-RR one is built the moment its preceding round-robin completes. The play loop **halts at an incomplete `tournament` phase** (the *barrier*): once a mid-season tournament's bracket is built, no later `round_robin` phase plays until that bracket has been fully drained through the existing Play Single Round / Play Playoffs controls — so a mid-season tournament is resolved before the season resumes. The play-button label distinguishes the two roles: **"Until Playoffs"** when the following tournament is the season closer, **"Until Tournament"** when it is mid-season. **Part2c-3d** surfaces **per-tournament-block configuration** on the `tournament` phase. It lands one **live** knob — the **tournament cut** (`SeasonPhase.tournament_cut`, `PositiveSmallIntegerField`, `default=0` ⇒ no cut ⇒ all enrolled teams, byte-identical to today) — which admits only the **top N** of the *mode-ordered* seed vector into the bracket (`_seed_order_for_phase(phase)[:cut]`: a *playoff cut* on the **Standings** for `standings`, a *top-N-by-strength* cut for `strength`, a *random N-team draw* for `unseeded`), with the literal cut constrained to `{0} ∪ {n ≥ 4}` at compose time (the pure parser rejects `1..3` since every shipped format's `lock_and_build` needs ≥ 4 participants; a runtime cut that leaves < 4 on a tiny Season hits the existing degenerate `ValidationError`). The cut rides the composer wire as a third tournament-token field — `tournament[:mode[:cut]]` (e.g. `tournament:standings:8`; a bare `tournament` or `tournament:strength` keeps cut `0`, so Part2b/c-3c serialized values parse unchanged). Alongside it lands a **dormant** per-phase **`tournament_format`** column (all five `Tournament.FORMAT_CHOICES` declared, `default="single_elimination"`, carried forward verbatim by `next_season`) that stays **out of the composer/wire and unread by the build** this slice — the build still hardcodes the single-elimination bracket, the [c-3b→c-3c dormant→live] rhythm. The live non-single-elim **format** picker + the per-format sub-config (Series-length / advancer / Swiss-round slots) + the non-single-elim build land in **Part2c-3e**. **Part2c-3e** flips that dormant **`tournament_format`** column **dormant→live**: a `tournament` phase now builds in **any of the five formats** (`single_elimination` / `double_elimination` / `round_robin` / `round_robin_double_elim` / `swiss`) chosen **per phase**, with **full per-format sub-config parity** with the standalone tournament-create form — seven new `SeasonPhase` columns mirroring **Tournament**'s fields (the four bracket-depth Series-length tiers `final` / `semifinal` / `quarterfinal` / `earlier` ∈ {Bo1, Bo3, Bo5}; the RR→DE winners-/losers-bracket advancer counts `wb_advancers` / `lb_advancers`; the `swiss_rounds` count). The build is the same one auto-build path (the cut-then-seed order handed to the standalone bracket engine, consumed verbatim — the engine already builds + drains all five formats), so the SE-default (Series Bo1, advancers 0) finals stage stays byte-identical to the Part2c-1 single-elim playoff. The sub-config rides the composer wire as trailing positional tournament-token fields — `tournament:<mode>:<cut>:<format>:<fsl>:<ssl>:<qsl>:<esl>:<wb>:<lb>:<swiss>` — validated for **shape** at the pure parser (format in the five-set; each Series tier ∈ {1,3,5}; the (wb,lb) pair ∈ the six locked RR→DE combos `{4/0, 4/2, 8/0, 8/4, 16/0, 16/8}`, checked only for RR→DE) and for **count/parity** (≥ 4 participants, `wb ≤ N`, `wb + lb ≤ N`, even-N Swiss) defence-in-depth by the existing degenerate `lock_and_build` `ValidationError`s; `next_season` carries all eight fields forward verbatim. **Part2c-3f** surfaces season-linked **playoff game history** by widening the **Team History** screen's Overall-tab round corpus (and filling its `playoff_appearances` counter) to include the playoff rounds, identified through the `SeasonPhase → Tournament` FK chain (`Match.series_match → BracketNode → Tournament` where `Tournament.season_phases` is non-empty — distinguishing a season-embedded playoff from a standalone sandbox tournament) — playoff Matches stay `season=NULL, season_phase=NULL` (Part2c-1 decision #3 survives), so **Standings** and per-phase RR completion are untouched and the embedded Playoffs bracket screen is unchanged; and it makes the Play-dropdown window actions phase-aware over the tournament phase (see **Matchday**). **CONF-04** adds a **fifth `tournament_mode`** value — **`worlds`** — the only one that is **derived, never composed**: it rides no composer wire token, is skipped by the next-Season carry-forward, and is appended by **Start Season** itself (see **Worlds**). A `worlds` phase holds exactly ONE Season-wide bracket on the `SeasonPhase → Tournament` embed pointer with **no Conference linkage at all** — structurally the same shape as a flat Season's closing playoff — and it is deliberately **excluded** when resolving "the final per-Conference tournament phase" that **Worlds qualification** reads, so adding it never redirects qualification at its own bracket. Recorded in [ADR-0023](docs/adr/0023-season-phase-composable-structure.md).
_Avoid_: calling a Season phase a tournament **Bracket round** or a tournament **stage** (those are *intra-Tournament* tiers; a Season phase is a *Season-level* unit, one of which may *contain* a Tournament); calling it a "block" except as the builder-UI verb ("**+** Add block"); reading `Season.schedule_format` as the source of truth for play (the ordered phase list is, with the implicit-single-`round_robin` fallback); pointing a **Tournament** back at a **Season**/**League** (the FK is one-directional `SeasonPhase → Tournament`; Tournament stays season-agnostic — ADR-0019 survives); reading the **tournament cut** as a per-phase *format* selector (the cut only chooses *how many* of the mode-ordered teams qualify into the bracket — `tournament_format` is a separate, **dormant** column in Part2c-3d that does not yet change the build); treating `tournament_cut=0` as "no tournament" (0 means *no cut* — every enrolled team enters, today's behaviour); composing a **`worlds`** phase by hand or expecting one to survive a next-Season rollover (it is derived at Start Season); counting a `worlds` phase when asking which per-**Conference** `tournament` phase **Worlds qualification** reads (that lookup skips `worlds` phases by construction).

**Member night**:
A casual/social play session embedded in a **Season**'s flow as a `member_night` **Season phase** — the real-world laser-tag-venue analogue of an ad-hoc night among *whoever shows up*, not a structured round-robin or bracket. When the Season cursor reaches a `member_night` phase the user runs it per **Site**: pick one Site (or all Sites present) and the system draws **5–9** ad-hoc games from that Site's pool, each game splitting **12** drawn players into two *attempt-balanced* 6-player **Teams** with randomized **Roles** (reusing the LG-02x-1 drawn-team / random-role machinery — the games create `is_draw_team` Teams that **borrow** the real **Players**, so `PlayerRoundState` references the real Player and career stats stay unified). The games are **Season-attached** (`Match.season=<this>` AND `Match.season_phase=<mn phase>`) but **excluded from Standings** — they are *social, not ranked* — via the `.exclude(season_phase__phase_type="member_night")` predicate on the **Standings** / phase-completion corpora; the season-scoped **player-stat** screens carry a *member-nights filter* (include / exclude / only) so a viewer chooses whether casual games appear there. The phase is a **play-loop barrier** (like a mid-season **Tournament**): a `member_night` phase between `round_robin` phases halts the Season until it is run and complete. **Completion is derived** ([ADR-0033](docs/adr/0033-member-night-season-attached-social-play.md), no `SeasonPhase.state` field per ADR-0023): a `member_night` phase is complete **iff** at least one member-night Match exists for it **AND** every member-night Match for it is `is_completed` — so *before* the user runs it (0 games) the cursor parks on it, and *after* the run (all games played) the cursor advances.
_Avoid_: counting member-night games toward **Standings** (they are excluded — social, not ranked); treating member-night drawn Teams as enrolled Season Teams (they are `is_draw_team`, filtered from the regular Team list and never in the Season M2M); reusing the LG-02x-1 `compute_draw` for the per-game split (it requires `len(pool) % 6 == 0` and ≥ 24 — a member night draws **2** Teams of 6 from a 12–18 pool, its own balanced split); deriving member-night completion from a stored flag (it is derived from the games — no `SeasonPhase.state`).

**Site**:
A real-world Laserforce venue/region a **Player** calls home — the existing `Player.home_site` `CharField` (randomly assigned from `LASERFORCE_SITES` at generation; e.g. San Marcos, Sacramento, Syracuse). The **grouping key** for a **Member night**: a `member_night` run gathers a Site's pool from the **Season**'s enrolled-Team **Players** *plus* the **League**'s free-agent pool, filtered to `home_site == site`, and runs that Site's casual games among "whoever shows up" there. A member night runs **per Site** (one Site, or all Sites present in the pool).
_Avoid_: equating a Site with a **Conference** (a Conference is a first-class Season partition of **Teams** with its own intra-Conference scheduling; a Site is just the home-venue attribute on a Player, though a Conference may *informally* align with one); pulling a Site's pool from all Players globally (it is **League-bounded** — enrolled Teams + the League free-agent pool only, per the one-context ownership invariant).

**Home arena**:
An Arena map whose `site` is a Player's **Site**. There the Player gets a small bonus on awareness, decisions and positioning (CAL-18); a map with a blank `site` is nobody's Home arena.
_Avoid_: "home team" for the Red or Blue **Side** (a Side has no home; Players do).

**Conference**:
A named partition of a **Season**'s enrolled **Teams** into a self-contained competitive group — the laser-tag analogue of a ZenGM-"worlds" regional league (e.g. *California*, *Nevada*). A Season has **zero** Conferences (the default — one implicit all-Teams group, behaving exactly as a flat single-table Season) or **two or more**, each holding a **disjoint** subset of the Season's Teams. Conferences play **intra-Conference only** during the regular season — a Team meets only the other Teams of its own Conference, so a regular-season fixture is **always** within one Conference (never cross-Conference) — and each Conference produces its **own Standings**. Full lifecycle: each Conference runs its regular season, then its own **Regional playoff** (CONF-02), and the **Conference champions** feed a single cross-Conference **Worlds** Tournament that crowns the Season champion (Worlds is a later slice — CONF-03 qualification + CONF-04 the bracket). The intra-Conference rule covers **Season phases** of every kind: in a ≥2-Conference Season a `tournament` phase builds one bracket **per Conference** in all three seeding modes, so no cross-Conference fixture exists anywhere before Worlds. A Conference is a **Season-level partition orthogonal to Season phases** — a `round_robin` phase generates one round-robin *per Conference*, not one across the whole Season; the per-Conference schedules play in **parallel** on the shared **Matchday** calendar. A Conference may also carry its **own author-ordered Arena-map rotation** (CONF-06), read by the `rotate_by_conference` **Map mode** so each region plays its own arenas; the rotation is authored on the draft-Season Manage Conferences page and frozen at Start Season beside the team-id snapshot.
_Avoid_: reading cross-Conference fixtures of ANY kind before Worlds — not regular-season Matches and not tournament brackets (a `tournament` phase in a multi-Conference Season splits into one bracket per Conference); treating a **Conference champion** as the Season champion (`Season.champion_team` stays NULL until Worlds); calling it a "division" / "sub-league" / "region" (the canonical term is **Conference**, retiring the previously-reserved "Sub-league"); treating a zero-Conference Season as a special case (it is the default — one implicit all-Teams group, byte-identical to a flat Season).

**Regional playoff**:
The **Conference**-scoped playoff (CONF-02) that closes a Conference's regular season — the per-Conference analogue of the season-ending playoff a flat **Season** runs. In a ≥2-Conference Season a single `tournament` **Season phase** builds **N brackets, one per Conference**: each is a first-class **Tournament** in its own right (own participants, own seeding, own bracket, own champion), seeded from that Conference's OWN final **Standings** — the Match corpus scoped by `Match.conference` — rather than from the Season-wide table. The N regional playoffs are **parallel**, mirroring how the per-Conference regular-season round-robins overlay the shared **Matchday** calendar; the Season's phase does not advance until every one of them has drained. A zero- or one-Conference Season is untouched: it builds the single Season-wide bracket exactly as before.
_Avoid_: calling a Regional playoff's winner the Season champion (it is a **Conference champion**; `Season.champion_team` stays NULL through CONF-02 — only **Worlds** crowns a Season champion); seeding a Regional playoff from the Season-wide **Standings** (it seeds from its own Conference's Standings only); expecting a Regional playoff to rank its losers (a bracket exposes only its `champion` — a Conference's *second* and *third* **Worlds qualifier** are sourced from its regular-season **Standings** and from a **Last-chance qualifier** bracket respectively, never from this bracket's losing rounds).

**Conference champion**:
The winner of one Conference's **Regional playoff** — the `champion` of that Conference's **Tournament**. One per **Conference** per **Season**. It is the unit CONF-03 will union into the **Worlds** participant list; it is **not** a Season champion, and a multi-Conference Season that has crowned all its Conference champions still reports `Season.champion_team` as NULL.
_Avoid_: conflating it with `Season.champion_team` (that stays NULL until Worlds — CONF-01's rule, unchanged by CONF-02); treating it as a *qualifier list* (it is exactly one Team — the Conference's FIRST **Worlds qualifier**; how many Teams the Conference sends in total is set by its size, per **Worlds qualifier**).

**Worlds**:
The single cross-**Conference** Tournament that closes a ≥2-Conference **Season** and crowns its **Season champion** — the only place a cross-Conference fixture is ever legal. Worlds is a **Season phase of its own**, appended after the last per-Conference `tournament` phase and derived rather than authored: it is not composed in the create-League builder and not carried forward by the next-Season rollover, but materialises at **Start Season** for exactly those Seasons that have ≥2 **Conferences** *and* at least one per-Conference `tournament` phase to qualify from. A ≥2-Conference Season with no tournament phase at all still has **no Worlds** and still ends with a NULL `Season.champion_team`. Its field is the union of every Conference's **Worlds qualifiers**, ordered into seeds 1..M **tier-first**: every **Conference champion** outranks every regular-season qualifier, which outranks every **Last-chance qualifier** winner. Within a tier the order is by regular-season **rate** rather than raw totals — Conferences differ in size and so play different numbers of games, making raw points incomparable across regions. Its field size **M** is the sum of the per-Conference qualifier counts, so it is routinely not a power of two — and can be as small as **2** (two Conferences of 2–4 Teams each, one qualifier apiece). Worlds is played at **every** size: an M that is not a power of two gives the top seeds first-round **byes**, and M = 2 is simply the Worlds final. Until Worlds crowns a winner, `Season.champion_team` stays NULL for such a Season — a rule that holds through the regular season (CONF-01), through the **Regional playoff** phase (CONF-02) and through the **Last-chance qualifier** (CONF-03) alike; Worlds is the one event that resolves it.
_Avoid_: calling a **Regional playoff** "Worlds" (a Regional playoff is Conference-scoped and crowns a **Conference champion**; Worlds is the one cross-Conference event); expecting a flat or one-**Conference** Season to have a Worlds (it has none — its season-ending playoff crowns the Season champion directly, exactly as before); assuming the Worlds field is a power of two (M is the sum of per-Conference qualifier counts and is routinely 5, 7 or 9 — the top seeds simply bye); treating a small field as a reason to skip Worlds (M = 2 is a legal Worlds, played as a single final); expecting a Worlds on a ≥2-Conference Season whose composition has no `tournament` phase (there is nothing to qualify from, so no Worlds phase is created and the Season still ends championless); expecting the create-League composer or the next-Season rollover to carry a Worlds phase (it is derived at Start Season, never authored and never copied).

**Worlds qualifier**:
One **Team** that has earned a place in **Worlds**, together with the *provenance* that earned it. How many a **Conference** sends is set by the Conference's **size** — the count of Teams in its activation snapshot, fixed at Start Season and independent of any tournament cut: **2–4 Teams → 1 qualifier**, **5–8 → 2**, **9 or more → 3**. The three slots have distinct, fixed provenances: the first is the **Conference champion** (that Conference's **Regional playoff** winner); the second is the Conference's best regular-season finisher who is not already qualified (**Standings** rank 1, or rank 2 when rank 1 won the Regional playoff); the third is the winner of the Conference's **Last-chance qualifier**. A Conference too small to field a Regional playoff at all (2–3 Teams) still sends exactly one qualifier — its Standings rank 1, recorded as regular-season provenance but seeded in the champion tier — so **no Conference is ever unrepresented at Worlds**.
_Avoid_: reading the qualifier count off the **Regional playoff**'s field size or the phase's tournament cut (it is the **Conference**'s Team count that decides); treating the second slot as "the runner-up" (it is a *regular-season* placing, not a bracket result — the Regional playoff's beaten finalist has no special standing); expecting a qualifier count above 3 (three is the ceiling, however large the Conference).

**Last-chance qualifier**:
The second, smaller bracket a **Conference** of **9 or more** Teams runs to decide its **third** **Worlds qualifier** — a first-class **Tournament** like the **Regional playoff**, scoped to the same Conference and the same `tournament` **Season phase**. Its field is the **4 highest-ranked Teams of that Conference's regular-season Standings that are not already qualified** — i.e. excluding both the **Conference champion** and the regular-season qualifier — which is why it is **strictly sequential**: it cannot be seeded until its Conference's Regional playoff has crowned a champion, and its Conference's qualification is not settled until it has drained. The Season's `tournament` phase therefore does not advance until every Regional playoff **and** every Last-chance qualifier has completed.
_Avoid_: running it in parallel with its Conference's **Regional playoff** (its field depends on that bracket's champion); letting an already-qualified Team into its field (the point of the bracket is to give the *unqualified* their last chance); expecting one in a Conference of 8 or fewer Teams (there is no third slot to fill); calling its winner a **Conference champion** (it is a **Worlds qualifier** of third provenance).

**Standings**:
The ranked table of enrolled **Teams** within one **Season**, computed from that Season's completed **Matches** only — `is_completed=True`, `season=<this>`. **Match-keyed**: each Match contributes one outcome row per team (W / L / T) — Team's W = `Match.winner_id == team.id`, T = `Match.winner_id IS NULL`, L = otherwise. League points are **3W / 1T / 0L** applied to Match outcomes (not Round outcomes); "round wins" and "total score" are **secondary columns and tiebreakers**, not part of the points formula. **Tiebreak ladder** when two or more teams are tied on league points: (1) **Round wins** — sum of `Match.red_rounds_won` / `blue_rounds_won` over the team's Season Matches (each Match contributes 0 / 1 / 2 to one team's total), higher wins; (2) **Total score** — cumulative Match points scored *for*, summed across the team's Season Matches (the team's side of `Match.red_total_points` / `blue_total_points`, which includes the 10,000-point team-elim bonus), higher wins; (3) **alphabetical by Team name** — stable, deterministic, cheap (mirrors the HX-02 / LG-00c deterministic-tiebreak precedent).
_Avoid_: counting league points per **Round** (3-per-Round would imply up to 6 points per Match — Standings is Match-keyed; round wins is a tiebreaker, not a point source); including standalone Rounds (no `Match.winner`); including incomplete Matches (`is_completed=False` rows are excluded entirely from the table); using point differential or head-to-head as a tiebreaker (PLAN names round wins + total score only; head-to-head is the separate HX-03 surface).

**Standings form**:
The recent-results trend columns on the **Standings** table (LG-06g) — **Streak** and **Last-5 (L5)** — surfaced in **two grains** side by side. The **Match-keyed** pair (overall trend) reads the same completed-**Match** corpus as the Standings W/L record: a Match result for a team is W (`Match.winner_id == team`), L (other team won), or T (`winner_id IS NULL`). The **Round-keyed** pair (week-to-week trend, one **Round** ≈ one **Matchday**) reads **every persisted Season Round** — including the first Round of an in-progress (`is_completed=False`) Match — with each Round's result taken from raw `GameRound.red_points` vs `blue_points` (tie when equal). **Streak** is the current run of identical results from the most recent game (`"W3"` / `"L2"` / `"T1"`); **Last-5** is the W-L-T over the last five (`"3-1-1"`). Both grains order chronologically by `date_played` then `id`, most-recent last.
_Avoid_: reading L5/Streak off **Round** outcomes for the Match-keyed pair (it mirrors the Match-keyed W/L record); excluding in-progress Matches' Rounds from the Round-keyed pair (the week-to-week grain deliberately counts them); using the **Match**-level `red_*`/`blue_*` fields for the Round result (those are team-position-keyed, not physical-side — see **Side split**).

**Side split**:
The per-physical-**Side** breakdown columns on the **Standings** table (LG-06g) — a **Team**'s record and points split by which physical **Side** (red or blue) it actually held each **Round**, over **every persisted Season Round** (the same Round-keyed corpus as the Round-grain **Standings form**, including in-progress Matches). Four numbers: a **Red record** (W-L-T of Rounds physically played on the red Side) and **Blue record**, plus **Red points** / **Blue points** (total points the team scored while on each Side). Read from the **Round** itself — `GameRound.team_red`/`team_blue` give the physical Side and `red_points`/`blue_points` the Side score — never from the **Match**-level `red_*`/`blue_*` fields (those are team-position-keyed: `Match.red_round2_points` is `team_red`'s points while it physically played *blue* in Round 2, so a Match-level read would mis-attribute the Side).
_Avoid_: deriving the Side split from `Match.red_rounds_won` / `red_total_points` (team-position-keyed, not physical Side); counting only completed-Match Rounds (the split is Round-keyed and counts in-progress Matches' Rounds, matching the Round-grain **Standings form**).

**Matchday**:
One slot in the `generate_schedule(...)` mirror pattern. The 1-based ``matchday`` field on `ScheduleFixture`. Multiple fixtures share a matchday — one per pairing (round-1 matchdays `1..N-1` carry the first leg; round-2 matchdays `N..2*(N-1)` carry the mirrored leg). The scheduling unit is the **Round**, not the matchday — a matchday holds multiple `ScheduleFixture` rows. The **Play One Week** action plays every Round in a single Matchday; **Play Two Months** plays the next 8 Matchdays; **Play Until End of Season** plays every unplayed Round regardless of Matchday — relabeled **"Until Playoffs"** when a *season-ending* `tournament` **Season phase** follows the round-robin, and **"Until Tournament"** when the following `tournament` phase is *mid-season* (LG-02-Part2c-1 / Part2c-3c; same `play_until_end` behaviour, label text only). When the following `tournament` phase is **mid-season**, the window actions halt at it (the play-loop *barrier*, LG-02-Part2c-3c): no Matchday belonging to a `round_robin` phase **after** an incomplete mid-season tournament is played until that tournament's bracket has been drained. Once the regular season completes and the playoff bracket is built, two playoff actions drain it: **Play Single Round** plays one bracket node (one tournament **Match**), and **Play Playoffs** drains the whole bracket to crown the **Season** champion. The calendar date of a Matchday is `Season.start_date + (matchday - 1) * 7 days`. **Season-global / continuous across multiple round-robin phases** (LG-02-Part2c-2): when a **Season** has more than one `round_robin` **Season phase**, each phase's `generate_schedule(...)` matchdays are **offset** by the sum of all prior RR phases' matchday spans, so the whole Season is one monotonic `1..N` matchday calendar with no overlap (RR2's first matchday is globally later than RR1's last). The Matchday number is therefore Season-wide, not phase-local — the play-loop window actions (Play One Week / Two Months / Until End) select a contiguous *global* matchday window that naturally spans the RR1→RR2 boundary, and the `start_date + (matchday - 1) * 7` date derivation keeps working unchanged. A **`double_round_robin`** `round_robin` phase (LG-02-Part2c-3a) doubles its own matchday span within the one phase: it emits the single-RR fixtures at `leg=1` (matchdays `1..2*(n-1)`) then the same fixtures again at `leg=2` offset to `2*(n-1)+1 .. 4*(n-1)`, so each pair plays twice on one sequential calendar (leg 2 entirely after leg 1) and the global cross-phase offset above stacks on top of this per-phase doubled span. **The window actions are phase-aware over the tournament phase** (LG-02-Part2c-3f): when the cursor sits on a built `tournament` phase, **Play One Week** drains one **Bracket round** (every playable **Bracket node** at the current depth to its series clinch), **Play Two Months** up to 8 Bracket rounds, and **Play Until End** drains to the **Season** champion — the separate **Play Single Round** (one **Match**) / **Play Playoffs** (drain all) controls remain. Playoff Rounds are **not** `ScheduleFixture`s, so they carry **no** Matchday number and **no** calendar date — the playoff cadence is play-ordering only.

**One Week (Live)**:
A **play-now-and-watch** variant of **Play One Week** — it plays the **Current team**'s game of the next **Matchday** *immediately* (committing it to the database), kicks off the **rest** of the Matchday (or the rest of the playoff **Bracket round**) as a **background** run, and then opens a read-only **replay** of the manager's just-played game that the user watches back tick-by-tick (play / pause / scrub, reusing the SIM-05 playback surface, fed from the *persisted* event log). The results are **final the moment the action runs** — there is **no preview, no commit step, and no discard**: the user cannot watch, dislike the result, and retry. For a round-robin **Matchday** the watched unit is the **Current team**'s single **Round**; for a playoff it is the **Current team**'s next 2-**Round** Match (offered only while that team is still alive in the **Bracket**). When the **Current team** has a bye that Matchday there is nothing to watch and the action just runs the week in the background. Distinct from **Play One Week** (plays the whole Matchday with no replay surface) and from **Replay** (re-running an already-persisted **Round** from its **RNG seed** — here the replay is just the SIM-05 playback of the game that was already committed).
_Avoid_: reading it as a *preview* (the game is committed before it is watched — there is no hold-and-confirm and no take-back); expecting the rest of the Matchday to be simulated synchronously (it runs in the background — the dashboard may briefly show the week still completing); reading "Live" as server-side tick *streaming* (the watched game is computed in full and replayed client-side, exactly like any committed Round's event log — there is no streaming protocol).

**Current team**:
The **Team** within a **League** that the user manages — the one whose **Players** they can edit. Persisted as `League.current_team` `ForeignKey(Team, null=True, blank=True, on_delete=SET_NULL, related_name="managed_in_leagues")` on the `League` model. Set by **LG-01b** at League create time to the alphabetically-first Team produced by `_generate_teams` (`league.current_team = sorted(created_teams, key=lambda t: t.name)[0]` inside the `@transaction.atomic` body, between the `League.objects.create(...)` and `Season.objects.create(...)` calls). `SET_NULL` on **Team** delete means deleting a Team nulls the FK on every League pointing at it without cascading the League out of history. **LG-01g** uses `Current team` as the default target of the **LG-01f** sidebar's TEAM > Schedule entry via the order-(a)-(b)-(c) fallback chain (`league.current_team` if enrolled in the displayed **Season** → first alphabetical in-Season Team → `None`/disabled); on a hand-typed `team_schedule` URL the picked Team is whatever the URL says, and `Current team` is shipped in the view context as a forward-compat "your team" hint on the picker dropdown. The reverse accessor `team.managed_in_leagues` is plural because a single Team may plausibly be the `Current team` of multiple Leagues (no DB-level uniqueness constraint). **Single-player `league` mode IS career mode** (CAR-01 — there is no separate `career` `League.mode` value; the existing single-player league flow is the career, and the deferred `multiplayer` mode is the contrast where each user is locked to their Team for the League's duration). `Current team` is therefore the **manager's current career Team** — the one the single local user (the **Manager** — an *implicit* identity until UX-01, now the **Account** held in the row's `manager` FK) controls across the League's Seasons. **CAR-01** replaces the LG-01b alphabetical auto-set with **manager-driven assignment** — the user *picks* their `Current team` at create-League time rather than receiving the alphabetically-first Team — and is the slice that promotes the LG-05 fixed `DEFAULT_SCOUTING_BUDGET` to a real per-Team allocation.
_Avoid_: equating **Current team** with "the manager" (`Current team` is the *Team* the manager controls, not the manager — and the manager is an *implicit* single-local-user identity with no `Manager` model per the CAR-01 grill, not a persisted entity); inventing a separate `career` `League.mode` value (single-player `league` mode **is** career mode); assuming uniqueness (`related_name` is plural — a single Team can be the `Current team` of multiple Leagues, and the LG-01g sidebar fallback chain depends on this being unconstrained); reading `Current team` as the same Team for every **Season** in a League (it is a single FK on the League, but it is *recomputed* per render via the LG-01g order-(a)-(b)-(c) chain to defend against admin actions that remove the Team from the displayed Season's M2M — so the *effective* Team picked for the sidebar link may differ from `league.current_team` on Seasons where the latter is no longer enrolled); treating LG-01g's auto-set as a permanent assignment (it is the LG-01b create-time default; the user — or CAR-01 later — may overwrite `league.current_team` to any Team).

**Manager**:
The **Account** a row belongs to — a nullable `manager` FK to `settings.AUTH_USER_MODEL` on each **Ownership root**, which is what UX-01 promotes from the pre-UX-01 "implicit single local user with no persisted `Manager`/`User` row" state. In single-player career mode (single-player `league` mode **is** career mode) the Manager of a **League** is also the human who runs its **Current team** across that League's Seasons; the career *seat* stays expressed as `League.current_team` and is deliberately **not** a second FK. Distinct from the **Owner** — the Manager's notional boss, who judges the Manager via the **Owner evaluation** and exists only in fiction, never as an Account.
_Avoid_: conflating the Manager (a real login) with the **Owner** (the fictional boss) or with the **Current team** (the Team the Manager runs); reading `manager` as "the career seat" (every one of a League's N generated AI **Teams** carries the creating Account as Manager — the seat is `League.current_team`); confusing the new `Team.manager` Account FK with the pre-existing `Team.managed_in_leagues` reverse accessor of `League.current_team`, one character apart in intent and opposite in direction.

**Owner mood**:
The **Owner**'s cumulative judgement of the **Manager** over a **Manager tenure**, summed across three **Mood factors** — *wins*, *playoffs*, *money*. Each factor's cumulative total is capped at a small positive ceiling (you cannot win the game by maxing one factor, but you can lose it by neglecting one); when the summed mood falls to/below the firing threshold and the **Grace period** is over, the Manager is **Fired** (CAR-02, modelled on the ZenGM owner-mood / `genMessage` system). Accumulates within a tenure and resets to a fresh start on **Reassignment**. The *money* factor is **neutral unless the League's Finance subsystem is enabled** (the **Finance toggle**, FIN-01); a finance-OFF League is judged on *wins* + *playoffs* alone.
_Avoid_: reading Owner mood as a single-season threshold (it is *cumulative* across the tenure, with per-factor caps — a banked good season cushions a bad one); expecting the *money* factor to move in a finance-OFF League (it stays neutral unless the **Finance subsystem** is on).

**Mood factor**:
One of the three inputs to **Owner mood**: *wins* (the **Current team**'s regular-season record judged against a .500 baseline), *playoffs* (missed / advanced-but-no-title / champion of the Season's embedded `tournament` **Season phase** bracket — **neutral when the Season has no playoff phase**), and *money* (**Season profit** vs. expectation — neutral unless the **Finance subsystem** is enabled via the **Finance toggle**, FIN-01).
_Avoid_: deriving the *playoffs* factor from final **Standings** rank (it reads the embedded bracket — seeded = "made playoffs", champion = title; a Season with no `tournament` phase scores the factor neutral); double-counting standings into both *wins* and *playoffs*.

**Manager tenure**:
The unbroken run of Seasons a **Manager** controls one **Current team**. Begins at **League** founding (CAR-01 assignment) or at a **Reassignment**, and ends when the Manager is **Fired**. **Owner mood** accumulates within a tenure and resets at the next; the **Grace period** is measured from the tenure's start.
_Avoid_: treating tenure as spanning a firing (a **Fired**-then-**Reassigned** Manager begins a *new* tenure with fresh mood and a fresh **Grace period**).

**Grace period**:
The first few Seasons of a **Manager tenure** during which the Manager **cannot be Fired** regardless of **Owner mood** — the "you just took over / the team is rebuilding" cushion. Measured from the tenure's start.
_Avoid_: applying the Grace period across a **Reassignment** boundary as if it were one continuous span (each tenure gets its own).

**Owner evaluation**:
The once-per-Season verdict the **Owner** delivers on the **Manager**, derived from **Owner mood**: *retained*, **Hot seat** (a warning that another poor Season risks firing), or **Fired**. Surfaced on an end-of-Season evaluation screen shown *after* the Season completes and *before* the pre-season rollover, and **browsable for past Seasons** (one immutable evaluation is recorded per Season of the League, so prior verdicts — including past firings — survive across tenures). The whole evaluation → **Hot seat** → **Fired** → **Reassignment** lifecycle is **single-player career-mode only** — it runs **only when `League.mode == "league"`** (CAR-03). A **`multiplayer`** League (each user locked to their Team for the League's duration) and any non-`league` mode record **no** Owner evaluation, never fire, and roll straight into the next Season; the gate is a positive allowlist on `league` mode, so any future non-career mode is inert by default.
_Avoid_: reading the Owner evaluation as part of the pre-season rollover (it is the gate *before* it); expecting a past Season's evaluation to be recomputable from current state alone (each Season's evaluation is recorded when it happens, since firings reset the tenure and mood); applying the evaluation / firing / reassignment in a non-`league` (e.g. `multiplayer`) League (CAR-03 gates the entire lifecycle to `league` mode — a multiplayer user cannot be fired or transferred).

**Hot seat**:
The warning state of an **Owner evaluation** — the **Manager** is not **Fired**, but projected to be if performance does not improve (the ZenGM "another season like that and you're fired" signal).
_Avoid_: treating Hot seat as a firing (it takes no action — it is a forward-looking warning surfaced on the evaluation screen).

**Fired** / **Firing**:
The **Owner evaluation** outcome that removes the **Manager** from their **Current team**; the Manager then performs a **Reassignment**. Has **two independent triggers**, both suppressed during the **Grace period**: (1) **Owner mood** at/below the firing threshold (the always-on performance firing), and (2) the optional **Luxury-tax challenge firing** (FIN-05) — paying the **Luxury tax** in the just-completed Season, independent of mood. Whichever trigger fired is recorded immutably on the Season's evaluation as the *firing reason* (mood vs luxury tax) so the evaluation screen can name it; the luxury-tax trigger is checked **first**, so when both hold the reason is the luxury tax.
_Avoid_: firing during the **Grace period** (both triggers are suppressed there — a mood collapse *or* a luxury-tax payment in a Manager's grace Seasons does not fire them); treating the luxury-tax trigger as mood-driven (it fires on the tax payment alone, regardless of how good the mood is).

**Luxury-tax challenge firing**:
An optional per-**League** rule (off by default, chosen at League creation, never edited mid-League) that **Fires** the **Manager** outright whenever their **Current team** pays the **Luxury tax** in a completed Season — independent of cumulative **Owner mood**, mirroring ZenGM's `challengeFiredLuxuryTax`. Checked **before** the mood firing and inside the same **Grace period** gate (no luxury-tax firing during grace). Inert unless the League's **Finance toggle** is also ON (no finances ⇒ no payroll ⇒ no luxury tax ⇒ nothing to fire on), and — like the whole firing lifecycle — inert outside single-player `league` mode (CAR-03).
_Avoid_: expecting the luxury-tax firing to respect or interact with **Owner mood** (it is a separate, mood-independent trigger); expecting it to fire during the **Grace period** or in a finance-OFF / non-career League (all three suppress it); reading it as the default behaviour (it is opt-in per League).

**Reassignment**:
The post-**Firing** selection of a new **Current team** from the worst-performing eligible teams of the just-completed Season (the just-left Team excluded — no immediate re-hire), which begins a fresh **Manager tenure** and **Grace period**. The user picks the new Team from a "New Team" screen.
_Avoid_: re-assigning the Manager to the Team that just fired them; treating Reassignment as a voluntary mid-tenure switch (voluntary switching — the rival-offer "good outcome" — is deferred; Reassignment here is firing-driven only).

**Team schedule**:
The per-**Team** view of one **Season**'s schedule — the LG-01g surface at `/leagues/:id/team/schedule?team=<team_id>`, occupying the LG-01f sidebar's TEAM > Schedule slot. League-scoped URL with the Season resolved implicitly from `League.active_season` (falling back to the most-recent completed Season, mirroring the LG-01c `displayed_season` chain). Renders two columns — **Upcoming Games** (unplayed `(fixture, round_number)` pairs from `generate_schedule(...)` filtered to fixtures involving this Team) and **Completed Games** (one row per persisted `GameRound` for a Match where `team ∈ {team_red, team_blue}`) — at per-**Round** granularity, so the two **Rounds** of one **Match** appear as two separate entries on their respective matchdays. A partial Match (Round 1 played, Round 2 not) naturally splits: its Round 1 lands in Completed, its Round 2 in Upcoming. Each entry renders as `(R) <red_team> VS (B) <blue_team>` with the per-Round Side annotation; for Upcoming Round 2 entries the schedule's `team_a` / `team_b` are swapped view-side so the displayed Sides reflect the per-**Match** colour swap (the round-2 simulator call reverses team args, so the displayed Sides match what will actually be persisted). The Team picker (top-right dropdown) is scoped to the displayed Season's enrolled Teams; switching changes the `?team=` query param. Distinct from the **League schedule** (`/leagues/:id/seasons/:seasonId/schedule`, all fixtures across all Teams).
_Avoid_: keying the URL on `season_id` (the URL is League-scoped; the Season is implicit); rolling Round 1 + Round 2 into one row (per-Round granularity preserves the Side annotation and the W/L per-Round; partial Matches lose their natural split otherwise); reading Round 2 fixture Sides off `ScheduleFixture.team_a` / `team_b` directly (the schedule normalises `team_a = min(pair)` regardless of round — Round 2 Sides must be flipped view-side to match the per-Match colour swap).

**Map mode**:
The per-**Season** enum on `Season.map_mode` ∈ `{none, single, random_per_round, rotate_by_matchday, rotate_by_conference}` determining how each **Round**'s **Arena map** is chosen. `none` (default) runs every Round on the **3-zone fallback** — the LG-01d behaviour today, with no `arena_map` attached to the Round. `single` uses one fixed Arena map for every Round of the Season. `random_per_round` draws per Round from `Season.map_pool` deterministically by fixture identity — Season id, matchday, round number, and both team ids — see **Per-fixture map resolution**. `rotate_by_matchday` (SUB-01) cycles through an **author-ordered** Season-level Arena-map list keyed on **matchday alone** — every fixture played on matchday *N* uses `list[N % len(list)]`, so a whole league night plays on one arena and the list advances by matchday; fully deterministic, no RNG. Its ordered source is the live `Season.map_rotation_ids_json` (author order, NOT the unordered `map_pool` M2M); the `map_pool` M2M is empty for this mode. `rotate_by_conference` (CONF-06) is the per-**Conference** analogue: each Conference carries its OWN author-ordered rotation and a fixture resolves from the rotation of *its* Conference — `list[N % len(list)]` on the same Season-global **Matchday** index — so *Nevada* games run the Nevada arenas while *California* games run California's on the very same league night. Unambiguous by construction, since a regular-season fixture is always intra-**Conference**. It requires a ≥2-Conference Season: both Season-level lists (`map_pool`, `map_rotation_ids_json`) stay empty, and every Conference's rotation must hold ≥1 map. Locked at create-**League** time via the LG-01b `CreateLeagueForm` (the form gains `map_mode` + `map_pool` + the ordered `map_rotation` input, with cross-field `clean()` rules enforcing the mode-vs-pool invariant); mid-League changes are admin-only via Django admin's `SeasonAdmin`. Distinct from a `GameRound.arena_map` — that field is the *result* of the per-fixture resolution, persisted on the Round as a row attribute by `_flush_to_db`, NOT the per-Season configuration.
_Avoid_: confusing **Map mode** with `schedule_format` (the latter controls fixture generation — `single_round_robin` is the only v1 value; **Map mode** controls per-Round map choice and is orthogonal); reading `GameRound.arena_map IS NULL` as proof the Season is `map_mode=none` (a `random_per_round` Season with an admin-deleted pool entry resolves defensively to `None` for that one fixture too — the Round-level `arena_map` is a per-fixture outcome, not a per-Season configuration); confusing `rotate_by_matchday` (the Season-level, SUB-01 mode — one author-ordered list keyed on matchday, shared by every fixture on that matchday) with `rotate_by_conference` (the CONF-06 mode — one author-ordered list *per* **Conference**, so simultaneous fixtures on the same matchday run different arenas); composing `rotate_by_conference` on a Season with zero **Conferences** (it has no rotation to read and is rejected at create and at Start Season); expecting a `rotate_by_conference` Season to survive a next-Season rollover as such (the rollover carries no Conferences, so the mode **downgrades to `none`** — see **Map pool**); reading a `rotate_by_conference` mode as covering **Regional playoff** / **Worlds** games (bracket **Matches** carry no `arena_map` at all and always run the 3-zone fallback — the mode governs regular-season fixtures only).

**Map pool**:
The M2M `Season.map_pool` from a **Season** to **Arena map** (`core.models.ArenaMap`). The form-side picker is restricted to Arena maps with at least one confirmed `MapZoneConfig` via the existing `matches.forms._maps_with_confirmed_config()` helper (also used by `MatchSetupForm` / `SingleRoundSetupForm`) — half-built maps without a confirmed config are excluded. Frozen at **Season** activation via the JSONField snapshot `Season.starting_map_pool_ids_json` (sorted-ascending list of `ArenaMap` ids — mirrors the LG-01 `starting_team_ids_json` snapshot precedent and the "snapshot at activation" pattern for ensuring deterministic mid-cycle reads). Pool-size constraints by **Map mode**: must be empty when `none`, exactly 1 when `single`, ≥1 when `random_per_round`, and empty when `rotate_by_matchday` (which uses the ordered `Season.map_rotation_ids_json` ≥1 list instead of the `map_pool` M2M). The `rotate_by_conference` mode stores its lists one level down, on the partition itself: `Conference.map_rotation_ids_json` (live, author order) with the activation snapshot `Conference.starting_map_rotation_ids_json` — the exact order-preserving twin of the Season pair, written by `start_season`'s existing per-Conference loop alongside `starting_team_ids_json`. Pool-size constraint for that mode: both Season-level lists empty, ≥2 Conferences, and ≥1 map in every Conference's rotation (enforced on the **Manage Conferences** page at Save AND defensively at Start Season). The next-Season rollover carries no Conferences, so it carries no per-Conference rotations either and **downgrades** a `rotate_by_conference` Season's mode to `none` rather than rolling a mode the new flat Season cannot resolve. The `rotate_by_matchday` ordered list has its OWN snapshot field `Season.starting_map_rotation_ids_json` (author order frozen at activation, NOT sorted by id — order is load-bearing for the rotation), the order-preserving twin of `starting_map_pool_ids_json`; `next_season` carries forward `latest_completed.map_rotation_ids_json` verbatim (author order). The simulator never reads the live `Season.map_pool` M2M during play — it reads the frozen snapshot via `season.starting_map_pool_ids_json`, so admin-side pool edits to an `active` or `completed` Season don't drift the schedule's map sequence. Cleared / re-set by the LG-01b create form at League create time and by LG-01e's `next_season` carry-forward only — `next_season` reads `latest_completed.starting_map_pool_ids_json` (the snapshot) NOT `latest_completed.map_pool` (the live M2M), then `Season.objects.filter(id__in=pool_ids)` rehydrates the new Season's pool (admin-deleted rows silently drop out). A pool entry deleted after activation resolves to `None` (3-zone fallback) at simulation time — defensive, not a crash; the existing `arena_map=None` simulator default covers this case verbatim.
_Avoid_: reading the live M2M to determine which maps a Round was simulated with (use `GameRound.arena_map` on the Round itself, or `Season.starting_map_pool_ids_json` for the per-Season snapshot — the live `Season.map_pool` M2M may have drifted via admin edits); treating a `[]` snapshot as "pre-activation" (pre-activation is `starting_map_pool_ids_json IS NULL`; activated-with-no-maps is `[]` — the two states are deliberately distinct); modifying the M2M to "change the schedule's map sequence on an active Season" (the snapshot is the source of truth post-activation; admin pool edits to an active Season change only the read-only `Map mode`-label display, not the simulator's per-fixture map draw).

**Per-fixture map resolution**:
The deterministic per-**Round** **Arena map** draw for `Map mode = random_per_round`, `rotate_by_matchday` and `rotate_by_conference`. Performed by the module-level helper `matches.tasks._resolve_fixture_map(season, fixture, pool_by_id) -> ArenaMap | None`. For `random_per_round` it seeds a fresh `random.Random` instance per fixture with the byte-locked string `f"{season.id}|{fixture.matchday}|{fixture.round_number}|{fixture.team_a_id}|{fixture.team_b_id}"` (5 components, pipe-separated, no spaces, exact order), then `.choice(pool_ids)` picks one id from the frozen `starting_map_pool_ids_json` snapshot. For `rotate_by_matchday` it consumes **no RNG** at all — it reads the author-ordered `starting_map_rotation_ids_json` snapshot and returns `pool_by_id.get(ids[fixture.matchday % len(ids)])`, so the same matchday always yields the same arena (replay-faithful by construction, no seed chain interaction). For `rotate_by_conference` it consumes no RNG either — it looks the fixture's **Conference** up in the `{team_id: Conference}` map the play loop already builds (both teams of an intra-Conference fixture share one Conference, so `team_a_id` alone keys it) and returns `pool_by_id.get(ids[fixture.matchday % len(ids)])` off *that* Conference's `starting_map_rotation_ids_json`. Because the **Matchday** index is Season-global, a Conference's rotation keeps advancing across a **Season phase** boundary rather than restarting — identical to the Season-level mode. Every branch resolves `None` defensively on an empty snapshot, a missing Conference, or an admin-deleted row (the existing `arena_map=None` 3-zone fallback). The play loop bulk-loads `pool_by_id` once from the UNION of both snapshots' ids (`ArenaMap.objects.in_bulk((starting_map_pool_ids_json or []) + (starting_map_rotation_ids_json or []))`). Re-runs, task resumes, and **Replays** of the same fixture pick the same map (replay-faithful per fixture identity). Extends the SIM-07 / SIM-08 contract from "same seed + **Orientation** + rosters + map ⇒ same Round" to "same fixture identity ⇒ same map ⇒ same Round" — fixture identity is now the upstream replay anchor for `random_per_round` Seasons. Lives in `matches/tasks.py` (NOT `matches/season_dashboard.py`, where LG-01h pinned a frozen no-Django import allowlist that would be broken by even a duck-typed helper). Consumes a Python stdlib `random.Random` instance separate from the simulator's RNG, so map choice does NOT perturb the SIM-07 seed chain (the simulator's `rng_seed` is unchanged and deterministic across `random_per_round` Seasons). Called from both the async `play_season_task` (Celery) and the synchronous `play_week` (in-request) paths via the same module-level entry point — both resolve the `pool_by_id` dict ONCE upfront via `ArenaMap.objects.in_bulk(starting_map_pool_ids_json)` (one ORM query regardless of fixture count) and pass it into the per-fixture helper call.
_Avoid_: re-using the simulator's `rng_seed` to derive the map (the two RNGs are deliberately independent so map identity is fixture-keyed, not seed-keyed — changing the per-Round simulator seed must not change which map that Round runs on); calling the helper inside `select_play_fixtures` or `matches/season_dashboard.py` (the helper takes a `Season` instance + `pool_by_id` dict — the LG-01c pure module's no-Django allowlist would be broken by importing `random` plus the implicit `Season` / `ArenaMap` types); confusing the per-fixture seed with the simulator's `rng_seed` (the per-fixture seed is a string consumed by `random.Random.__init__`'s seed hashing; the simulator's `rng_seed` is a small int passed to `random.seed()` — distinct mechanisms per [ADR-0005](docs/adr/0005-rng-seed-not-state-for-replay.md)).

**Per-10-minute rate**:
The third option of the LG-06d **Player Stats** rate toggle (alongside *Totals* and *Per Game*) — the laser-tag analogue of ZenGM's "Per 36". A summed count stat is normalised to a 10-real-minute window of the player's *actual playing time*: `count × 600 / total_uptime_seconds`, where `total_uptime_seconds` is the player's summed per-**Round** survival time across the scope being viewed (each Round's survival time is `min(was_eliminated_at, 1800) ÷ 2`, the same display-seconds derivation the **Uptime breakdown** uses; ÷2 is the TIME-01 tick→second boundary). 600 s = 10 min. The denominator is *uptime*, not scheduled round length, so an early-eliminated player's rate is not deflated by dead time — the intent is "production per 10 minutes of being in the game". 10 min was chosen over ZenGM's 36 because a 15-minute **Round** means most players survive at least that far, keeping the extrapolation modest. Applies **only** to the summed count columns; the averaged/ratio columns (**MVP score**, accuracy %, tag ratio, survival) are never rate-transformed. A player with zero total uptime defensively yields `0.0`. Sorting operates on the rate-adjusted (displayed) value, not the underlying total.
_Avoid_: using scheduled round length (`GP × 15 min`) as the denominator (that makes Per-10 a constant ×0.667 of Per Game — no new information); rate-transforming MVP / accuracy / tag ratio / survival (they are already per-Round means or ratios); reading "Per 10" as 10 *ticks* (it is 10 real minutes = 1200 ticks = 600 display-seconds).

**Career view (league-scoped)**:
The "Career" entry in the LG-06d `?season=` selector on the season-derived league screens — an aggregation scope that sums across **every Season of the current League** (not a single **Season**, and not all-time across all Leagues). Distinct from the global per-**Player** career page (HX-01, `/players/:id/stats`) which spans every Round the player ever played in any context; the league Career view is bounded to the one League whose screen is being viewed. Selecting Career swaps the screen's source queryset from `…match__season = <chosen season>` to `…match__season__league = <this league>` — the existing pure aggregation modules are reused unchanged (they consume a flat list of per-Round dicts and are indifferent to whether it spans one Season or all). The default scope when no `?season=` param is present remains the screen's `displayed_season` (active Season, else most-recent completed), **not** Career.
_Avoid_: aggregating all-time across Leagues (that is the HX-01 global career page — the league Career view is League-bounded); treating Career as the default (the default is `displayed_season`); reading Career as a separate UI control (it is one option inside the single `?season=` selector, mirroring ZenGM, which folds its Career Totals view into the season dropdown).

**Watch list**:
A **per-League** set of **Players** a user has flagged to follow — the bookmark backing the LG-06f **Watch List** screen, which renders those Players in the full **Player Stats** column set (zero-filled for a watched Player with no **Rounds** in the displayed scope, so the set stays stable across the `?season=` selector). Owned **per Account, per League** (ANG-01e; before that it lived in the browser session) — deliberately separate per League because Players are League-scoped entities and the same name may recur across Leagues as distinct **Player** rows. Only a Player on one of the League's enrolled Teams or in its free-agent pool can be watched. Membership is mutated only through the **Watch flag**; the Watch List screen additionally keeps a **Remove All** control (clears that League's list). Storage is disposable — the move from the session to the Account carried no lists over ([ADR-0004](docs/adr/0004-simulation-data-is-disposable.md)).
_Avoid_: treating the watch list as global / cross-League (it is per-League — a Player watched in League A is not watched in League B); treating it as per-browser-session (it belongs to the Account, so it follows the manager across browsers and the API); expecting a watched Player with no games in the displayed Season to vanish (the screen zero-fills them so the bookmark set is stable).

**Watch flag**:
The in-row toggle control (a small flag after a **Player**'s name, ZenGM-style — grey when un-watched, red when watched) that adds/removes that Player from the current **League**'s **Watch list**. Rendered by a shared partial on every League screen that lists Players (Player Stats, Player Ratings, Free Agents, League Leaders, Statistical Feats, Team Roster, Team History, and the Watch List screen itself — where it **replaces** the per-row Remove button). Toggling is an instant SPA call to the per-League watch-list endpoint (`PUT` / `DELETE /api/leagues/<id>/watch-list/<player_id>/`) that adds or removes the Player in the Account's list for that League (a Player outside the League cannot be added); the flag re-colours in place with no page reload (the LG-01d inline-fetch precedent). The **league-agnostic** player career page (`/players/:id/stats`) deliberately has **no** Watch flag — it carries no `league_id` to scope the toggle; pinning a player page to a League and flagging it there is the separate **LG-06h** task.
_Avoid_: putting the Watch flag on league-agnostic / sandbox player surfaces (it needs a `league_id` for the per-League toggle — that is LG-06h's job, not LG-06f's); expecting the flag to round-trip a full page load (it is an in-place `fetch()` toggle, like the LG-01d Play dropdown).

**League player page**:
The per-**Player** detail surface pinned to one **League** — the LG-06h route `/leagues/:id/players/:playerId`, the in-League destination of every player-name link on the eight LG-06f League screens. Mirrors the reference product's player profile: a bio block, **Overall rating** + a grouped view of the Player's 19 current **Stats**, and (the one league-scoped body section) a **Regular-Season stats table** — one row per **Season** of *this* League the Player has **Rounds** in, plus a Career-in-League total row (the **Career view (league-scoped)** aggregation reused, never all-time). Carries the per-League **Watch flag** (the surface LG-06f could not cover, since the global career page has no `league_id`). **Lenient**: any existing (League, Player) pair renders — a Player with no history in this League (e.g. a current member of the League's `free_agent_pool` with no games yet) shows the profile with the league-scoped section in its empty state, never a 404. Distinct from the **global** per-Player career page (HX-01, `/players/:id/stats`), which spans every Round in any context and is league-agnostic; the League player page links *out* to it via a header link for the all-time view. Sections with no backing model yet — **Potential** (LG-05), Playoffs stats (LG-02), per-Season ratings history (LG-04/LG-05), Awards (LG-03), Salaries / Transactions (no finance/trade model) — render as inert "coming soon" stubs, not live data.
_Avoid_: aggregating the Regular-Season table all-time across Leagues (it is League-bounded — that is the HX-01 global page); 404-ing a Player who has never played in the League (lenient render with empty league-scoped sections is the contract); exposing a real **Potential** value (LG-05 owns the field — the slot is a `"—"` stub until then).

### Finance

**Finance subsystem**:
The per-**League** team-economy layer (FIN-01) that makes the **Money factor** of **Owner mood** live: each **Team** carries a spending **Budget**, every Season earns **Season revenue** and pays **Season expenses** (chiefly **Payroll**), and the resulting **Season profit** vs. an expected profit feeds the *money* axis the **Owner** judges the **Manager** on. Modelled on the ZenGM finance engine (see [`Screenshots_and_video_examples/finance_system/`](Screenshots_and_video_examples/finance_system/)), adapted to our domain: there is **no per-game money stream** (finances roll up once per Season at the pre-season rollover, since we batch-simulate **Rounds**, not stream games), **no contracts / free agency** (a **Player salary** is derived from the player's **Overall rating**), and a **single fixed market** (no population / market-size variance). Career-mode only — like the rest of the **Owner evaluation** lifecycle it operates only when `League.mode == "league"`.
_Avoid_: expecting a per-game cash flow (revenue/expenses are computed per Season at rollover, not per Round); looking for a contract / signing model (salaries are derived from **Overall rating**, not negotiated); treating finances as global (every figure is per-(Team, Season), and the whole subsystem is inert unless the **Finance toggle** is on).

**Finance toggle**:
The per-**League** switch, chosen at create-League time, that turns the **Finance subsystem** on or off (the ZenGM `budget` master-switch analogue). **OFF** (the default-equivalent "pure sentiment" mode) ⇒ no **Player salary**, no **Budget** spending, every simulated Team on default settings, and the **Money factor** held neutral — so the **Manager** is judged on *wins* + *playoffs* alone and the **League** behaves byte-identically to the pre-finance world. **ON** ⇒ the full economy is live and the *money* axis moves. The toggle gates only the money/finance layer; it does not change **Round** simulation, scheduling, or the *wins* / *playoffs* factors.
_Avoid_: reading OFF as "money factor zero by formula" (OFF skips the finance computation entirely — no salaries, no budgets, no profit — it is not "compute a profit of 0"); coupling the toggle to `League.mode` (mode gates the whole firing lifecycle; the Finance toggle is an additional, independent gate on the money layer only, meaningful only within a career `league`).

**Budget**:
A **Team**'s spending settings under the **Finance subsystem** — four **Budget level**s (**scouting**, **coaching**, **facilities**, **health**) plus a ticket price. The **Manager** sets their own Team's Budget; every other (AI) Team uses defaults. Each level converts to a dollar **Season expense** (cap-scaled). **coaching→Player development is live as of FIN-02** (see **Coaching effect**); **scouting→Potential is live as of FIN-03** (see **Scouting estimate edge**); **health→Availability is live as of FIN-04** (see **Health edge**); **facilities** additionally feeds the **Season revenue** / attendance side.
_Avoid_: expecting **scouting** to change a Player's realised ratings (it never does — it only sharpens or blurs the **Potential** *estimate*, the scouting wobble band; the live Stats are untouched); reading **coaching** as cost-only (since FIN-02 it also feeds **Player development** via the **Coaching effect**); reading **health** as the smoothed multi-Season average the other edges use (the **Health edge** reads the **current live** level per fixture — see its entry).

**Budget level**:
An integer **1–100** the **Manager** (or AI default) sets for one **Budget** category, with **34 neutral** (the ZenGM `DEFAULT_LEVEL` — zero gameplay effect, not 50). A level maps to a cap-scaled dollar **Season expense** and (once edges are wired in later FIN slices) to a saturating gameplay effect whose magnitude follows the games-played-weighted average of the level over the last few Seasons, so a single splurge barely moves the needle.
_Avoid_: reading 50 as neutral (neutral is **34** — distinct from the LG-05 **scouting budget** seam, whose neutral is **50**: the **Scouting estimate edge** maps the level-34 neutral onto a scouting-budget of 50); expecting an instant gameplay effect from a one-Season spike (effects lag via a multi-Season average).

**Coaching effect**:
The development edge a **Team**'s **coaching Budget level** buys under the **Finance subsystem** (FIN-02, the ZenGM `coachingEffect` analogue). At a **Finance-toggle**-ON League's rollover, the team's coaching level — taken as the **games-weighted average of the last few Seasons' levels** (a single splurge barely moves the needle; the **Budget level** smoothing rule) — maps to a signed factor that **scales the per-player base age-change directionally**: it *amplifies* growth and *softens* decline, so better coaching develops a roster faster and neglected coaching slower. The effect is **0 at the neutral level 34** (so every Finance-OFF Team, and any Team left at default, develops byte-identically to LG-04) and saturates at roughly **±0.09** (ZenGM's band). It feeds **Player development** only — it **never** touches **Potential** (that is FIN-03's scouting lane).
_Avoid_: reading it as a per-stat or additive bump (it is one signed multiplier on the shared base age-change, applied once per player before the per-stat curve); expecting it from the *current* upcoming level (it averages **completed** Seasons — this season's budget choice does not develop players until it has been played); letting it move **Potential** (coaching feeds realised development only).

**Scouting estimate edge**:
The **Potential**-estimate precision a **Team**'s **scouting Budget level** buys under the **Finance subsystem** (FIN-03, the scouting analogue of the **Coaching effect** — the wiring CAR-01 deferred). At a **Finance-toggle**-ON League's rollover, the team's scouting level — taken as the **games-weighted average of the last few Seasons' levels** (the **Budget level** smoothing rule, sharing FIN-02's helper shape) — maps onto LG-05's `scouting_budget` `[0,100]` seam, which sets the width of the gaussian **scouting wobble** around each player's projected **Potential** ceiling: a **higher** level tightens the band (a sharper estimate) and a **lower** level widens it (a blurrier one). The neutral **Budget level 34** maps onto the LG-05 neutral scouting-budget **50**, so a Finance-OFF Team — or any Team left at default — wobbles **byte-identically to LG-05** (the same `DEFAULT_SCOUTING_BUDGET`). It only ever moves the **estimate**, never a player's realised **Stats** / **Overall rating** / **Player development**, and stays outside the **Simulator** (no Score Calibration re-baseline). Distinct from the **Coaching effect** (which scales *realised* development) and from **Potential** itself (the value being estimated).
_Avoid_: reading it as changing a player's actual ratings or ceiling (it changes only the *noise width* of the estimate — the underlying projected ceiling is identical at any scouting level); expecting it from the *current* upcoming level (it averages **completed** Seasons, like the **Coaching effect**); conflating the two neutrals (Budget-level neutral is **34**, scouting-budget neutral is **50** — the edge maps one onto the other); perturbing the **Potential** RNG by the level (the single gauss draw is consumed regardless of the band width, so the develop sequence is unchanged).

**Player salary**:
The per-**Player** wage that contributes to a **Team**'s **Payroll** under the **Finance subsystem**. **Derived from the player's Overall rating** (cap-scaled), recomputed at the pre-season rollover — **not** a negotiated contract (there is no free-agency / signing model). A non-finance / **Finance toggle**-OFF League computes no salary.
_Avoid_: treating salary as a contract (no length, no negotiation, no released-player obligation — it is a derived function of **Overall rating**); reading it as a simulation input (salary feeds **Payroll** / finances only, never the **Simulator**).

**Payroll**:
The sum of a **Team**'s active-roster **Player salary** values — the team's wage bill for a Season, the dominant **Season expense** and the input to the **Salary cap**, **Luxury tax**, and min-payroll penalty.
_Avoid_: including released/former players (there are no contract obligations beyond the current roster — Payroll is just the active roster's salaries).

**Hype**:
A **Team**'s fan excitement under the **Finance subsystem**, a number from **0 to 1**. Winning raises it and losing lowers it, recomputed once per **Season** at the rollover from the Season's win rate. Hype drives attendance and so **Season revenue**. The figure a screen shows is the last settled Season's Hype, not a live in-Season value.
_Avoid_: reading Hype as a per-**Round** or per-game value (it moves once per Season); expecting it to move during a Season (it updates only when the Season settles).

**Season revenue** / **Season expenses** / **Season profit**:
The per-(**Team**, **Season**) money rollup computed at the pre-season rollover. **Season revenue** is earned (ticket / TV / sponsor / merch lines, scaling off a season attendance driven by *winning* — the ZenGM **hype** loop — and the **facilities** **Budget level**, with the market population fixed). **Season expenses** are paid (**Payroll** + the three Budget dollar amounts + **Luxury tax** / min-payroll penalty). **Season profit** = revenue − expenses; it is the figure the **Money factor** compares against an expected profit.
_Avoid_: computing these per **Round** / per game (they are per-Season, rolled up once at the rollover); reading **Season profit** as a stored running balance (it is the season's revenue minus expenses; a carried bank balance is a separate concept).

**Salary cap**:
The League-level dollar figure that (a) is the universal scaling baseline for every finance amount — **Player salary**, **Budget level** dollar costs, revenue lines, and the **Money factor**'s expected-profit anchor — and (b) sets the **Payroll** thresholds for the **Luxury tax** and the min-payroll penalty. A finance-OFF League has no salary-cap effect (the whole layer is inert).
_Avoid_: reading the cap as a hard roster-spending limit (it is primarily a scaling baseline + a soft luxury-tax threshold — exceeding it incurs tax, it does not block play); changing it mid-League casually (nearly every finance figure scales off it).

**Luxury tax**:
The end-of-Season penalty a **Team** pays when its **Payroll** exceeds the luxury threshold (a marginal rate on the amount over the line) — a **Season expense** that drags **Season profit**, and the trigger the optional **Luxury-tax challenge firing** (FIN-05) reads (paying it fires the **Manager** when that per-League rule is on). Paired with a **min-payroll penalty** (a charge for *under*-spending below the floor, so tanking payroll has no upside). FIN-01 ships both as expense lines; **tax redistribution** (sharing the collected tax with under-cap teams) is **skipped**.
_Avoid_: assuming paying the **Luxury tax** always fires the **Manager** (only when the per-League **Luxury-tax challenge firing** rule is enabled — by default the tax is a pure expense, FIN-01's behaviour); expecting collected tax to be redistributed to other teams (redistribution is intentionally skipped — the money leaves the economy).

**Injury**:
A **Player**'s temporary **unavailability** for a number of upcoming regular-season **fixtures**, introduced by FIN-04 — the domain's first availability concept. Rolled **outside the Simulator** (a separate RNG, never the **Seed chain**) **once per regular-season fixture played**, for each *fielded* Player, in a **Finance toggle**-ON career **League** only. The chance is a flat base rate scaled by **age** (older Players injure more — the only Player attribute that feeds it; the 19 **Stats** do not). An injury sets a remaining-games count that **decrements one per fixture** the Player's **Team** plays and is **reset to 0 at the `next_season` rollover** (injuries heal in the off-season; they never carry across **Seasons**). Tournament / playoff play is out of scope — only **regular-season** RR-phase fixtures roll injuries.
_Avoid_: looking for a mid-**Round** injury event (injuries are between-fixtures, never inside the tick loop — the Simulator is byte-untouched, no Score Calibration re-baseline); expecting injuries in a **Finance toggle**-OFF League or in a **Tournament** (neither rolls — finance-OFF is byte-identical to today); treating the unavailability count as a per-(Player, Season) snapshot (it is a live decrementing counter on the **Player**, cleared at rollover); confusing an **Injury** with **playing hurt** (an injured Player who fields anyway under the **Injury policy** is *available-but-debuffed*, not *unavailable*).

**Health edge**:
The **Availability** edge a **Team**'s **health Budget level** buys (FIN-04 — the fourth and final budget edge, the ZenGM `healthEffect` analogue). Better health **shortens an Injury's duration** (the drawn remaining-games count is scaled down); it does **not** change how *often* injuries strike (frequency is a fixed base rate × age). Unlike the **Coaching effect** and **Scouting estimate edge** — which read the games-weighted multi-Season average of their level at the rollover — the Health edge reads the **current live `budget_health` level at fixture time**, because injuries are a per-fixture in-season event (a mid-Season budget bump helps immediately). The neutral **Budget level 34** yields zero shortening; a **Finance toggle**-OFF Team rolls no injuries at all, so the edge is moot there.
_Avoid_: reading **health** as reducing injury *frequency* (it only shortens *duration* — "fewer/shorter" resolves to shorter-only here); applying the multi-Season smoothing the other budget edges use (Health reads the live current level); expecting the edge to do anything in a finance-OFF League (no injuries roll, so nothing to shorten).

**Injury policy**:
A **Team**'s per-Team choice of how it fields a **Roster** when a slotted **Player** is **unavailable** (an **Injury** in progress) at fixture time — **auto-substitute** (the default) or **play hurt**. **Auto-substitute** drops the best available replacement into the injured Player's slot for that fixture only (in-memory, restored after): the Team's **bench** first, then the **League**'s free-agent pool. **Play hurt** instead fields the injured Player with a transient **Stat** penalty (the strategic "my hurt star still beats a healthy scrub" choice — ZenGM's `playThroughInjuries`). The **Manager** sets their own Team's policy (on the Team Finances screen); every **AI** Team uses **auto-substitute**. Play-hurt is also the **universal fallback**: when auto-substitute finds no available body anywhere, the injured Player fields hurt — so an Injury *always* resolves to a valid 6-Player Roster and the **Simulator** is never handed a short roster.
_Avoid_: reading auto-substitute as cost-free (the fill-in is typically weaker and loses the **Preferred-role boost** in the slot — that gap *is* the cost the **Health edge** mitigates); expecting AI Teams to play hurt (they always auto-sub when a body exists, else fall back to hurt); treating "play hurt" as the Player being unavailable (a hurt Player *plays*, debuffed — distinct from a substituted Player who sits).

### Awards

**Season award**:
A per-**Season** recognition computed from the **Players**' **Rounds**, frozen by play (never authored) and surfaced on a Season Awards page. The set: **Most Points**, **Highest K/D by role** (one winner *per* **Role** — five awards), **Best Medic**, **Most Efficient Nuke**, **Best Accuracy**, plus the headline **Season MVP**. All Season awards are computed over the Season's **regular-season** corpus only — the **Rounds** of its `round_robin` **Season phase**(s) — *excluding* any embedded playoff **Rounds** (those feed the **Finals MVP** instead). A rate/mean-based award (Season MVP, Best Accuracy, Most Efficient Nuke) is gated by a **games qualifier** so a player with very few **Rounds** cannot win on a fluke; count/total-based awards (Most Points, Best Medic, K/D) are not, since the total already self-weights by games.
_Avoid_: computing Season awards over playoff **Rounds** (that corpus is the **Finals MVP**'s alone); treating "Highest K/D by role" as one overall winner (it is one per **Role**); applying the games qualifier to the total-based awards.

**Season MVP**:
The single headline **Season award** — the regular-season **Player** with the best mean **MVP score** across their **Rounds** (subject to the games qualifier). Surfaced both on the Season Awards page and in the **League History** row (next to **Champion** / **Runner-up**), mirroring the reference product. Distinct from the **Finals MVP**.
_Avoid_: conflating the **Season MVP** (regular-season, mean **MVP score**) with the **Finals MVP** (playoff-final corpus); ranking it on cumulative rather than per-**Round** **MVP score**.

**Finals MVP**:
The **Player** with the best **MVP score** across the **Rounds** of a **Season**'s *championship-deciding* playoff **Match** — the final **Bracket node** of the Season-embedded tournament phase. Exists only when the Season has a tournament/playoff phase that has crowned a champion; `None` otherwise (the **League History** Finals-MVP cell renders `—`). Its corpus is disjoint from every **Season award** (which are regular-season only).
_Avoid_: deriving the **Finals MVP** from the whole playoff bracket (only the championship-deciding **Match**'s **Rounds** count); surfacing a **Finals MVP** for a Season with no playoff phase (it is `None`).

### Tournaments

**Tournament**:
A standalone bracketed competition run in **sandbox mode** (LG-02 Part 1) — its own container of enrolled **Teams** plus a chosen format, producing a **Bracket** that **Advances** winners toward a final. **Decoupled from League/Season**: a Tournament is *not* a Season phase and owns its own Teams, distinct from a **Season** (a flat league with cumulative **Standings**). Surfaced as a sandbox "Tournaments" tab alongside Batch Sim — pick a format, import/select/generate Teams, then play game-by-game or all-at-once. Persisted as a real model (the **Bracket** is results-contingent — the semifinal's participants depend on the quarterfinal's outcome — so it cannot use the **Season**'s deterministic, fixture-less `generate_schedule` model; see [ADR-0019](docs/adr/0019-tournament-bracket-model.md)). *Deferred (Part 2):* a composable league-structure builder will let a **Season** embed a Tournament as one block of its flow; until then Tournament = the sandbox surface only.
_Avoid_: treating a Tournament as a **Season** phase or a **League** (Part 1 Tournament is its own sandbox container, not owned by a League); routing a Tournament's *results-contingent advancement* through the **Season** `generate_schedule` path (that path is deterministic from the team set and cannot model advancement — an **elimination** Bracket must not use it; a **Round robin**, which has no advancement, legitimately reuses its pairing algorithm); confusing a Tournament's standalone Teams with a Season's enrolled M2M.

**Bracket**:
The structure of **Bracket nodes** for a **Tournament**; the visual layout (rendered as a tree) through which winners **Advance** round by round to a final. A **single-elimination** field of N **Teams** is one tree of `N-1` decisive nodes across `ceil(log2(N))` **Bracket rounds**. A **double-elimination** field (LG-02c) is two coupled trees — a **Winners bracket** and a **Losers bracket** — joined by a **Grand final**: a Team is out only after its second loss, so the Bracket carries roughly twice the decisive nodes of single-elimination and a node's *loser* (not just its winner) has a destination (the **Drop** into the Losers bracket).
_Avoid_: calling an *elimination* Bracket a "schedule" (an elimination Bracket is a results-contingent tree, distinct from a **Season**'s flat `generate_schedule` fixture list); assuming one tree (double-elimination is two coupled brackets); assuming every Bracket is a tree at all (the **Round robin** format is a flat, edge-less Bracket whose pairings legitimately come from `generate_schedule` and whose champion comes from **Standings**, not a final).

**Bracket round**:
One tier of a **Bracket** — first round, Quarterfinal, Semifinal, Final, 3rd-Place — stored as an int depth (`bracket_round`) with a display label. In **double-elimination** the `bracket_round` int is namespaced by which sub-bracket it belongs to (**Winners bracket** / **Losers bracket** / **Grand final**), so the same `bracket_round` number can appear once per sub-bracket; a node's identity is its (sub-bracket, `bracket_round`, position). **Never shortened to "Round."**
_Avoid_: conflating a **Bracket round** with a **Round** (the 15-min game unit persisted as `GameRound`). A single **Match** at one **Bracket node** is itself two game **Rounds**; the bracket tier those Rounds sit in is the **Bracket round**.

**Bracket node**:
One structural slot in a **Bracket** — a `(bracket_round, position)` — holding two **Bracket seed** team-slots (filled by **Seeding** for the first round, by **Advancement** thereafter) and a **Series** of one-or-more **Matches** (LG-02b: the node holds a best-of-N Series; a **Bo1** Series — `series_length == 1` — is exactly the LG-02a single-Match node). The node's winner is the **Team** that **clinches** the Series (the first to win the majority of its Matches); each individual **Match** in the Series is itself made decisive — a tied **Match** is broken **best single-Round score → higher Bracket seed** so it counts toward exactly one side's tally (a `winner_id IS NULL` Match cannot stand at a node).
_Avoid_: treating a tied **Match** within a Series as terminal (Standings tolerates a tie; a Bracket must advance someone — apply the deterministic per-Match tiebreaker); confusing the **Series** count (in **Matches**) with the two **Rounds** inside each Match; calling the Series unit a "game" (it is a **Match**).

**Bracket seed**:
A **Team**'s tournament ranking within one **Bracket** (1 = top seed), determining its **Seeding** placement (1 plays the lowest seed, standard 1v8 / 4v5 pairing) and serving as the final **Bracket node** tiebreaker. An int `seed` on the tournament participant.
_Avoid_: confusing a **Bracket seed** with an **RNG seed** / **Master seed** / **Seed chain** — those are `random.seed()` integers for reproducibility; a Bracket seed is a Team's competitive ranking and touches no RNG.

**Seeding**:
Assigning **Bracket seeds** to a **Tournament**'s enrolled **Teams** and placing them into the first **Bracket round**'s nodes by standard bracket pairing. Distinct from a **Bye**.

**Advancement**:
A **Bracket node**'s winner moving into its parent node's open team-slot — the mechanic that fills the **Bracket** round by round as Matches are played. In **double-elimination** Advancement is paired with its sibling **Drop**: the winner Advances (up the **Winners bracket**, or up the **Losers bracket**, or into the **Grand final**) while the loser either **Drops** into a **Losers bracket** slot (if it had no prior loss) or is eliminated (if it was already in the Losers bracket).

**Bye**:
A top **Bracket seed** with no first-round opponent (non-power-of-2 field) that auto-advances to the next **Bracket round**. Distinct from the round-robin "bye sentinel" already used by `matches/schedule_generator.py` for odd-N **Season** schedules. In **double-elimination** a Winners-bracket Bye also produces no loser, so the **Losers bracket** slot that would have received that loser is empty and collapses (a **Drop bye** — the LB analogue of the WB Bye, resolved by the same auto-advance cascade).

**Winners bracket**:
The upper of the two coupled trees in a **double-elimination** **Bracket** — every **Team** starts here, and **Advances** through it exactly as in single-elimination until its first loss, which **Drops** it into the **Losers bracket**. The Winners-bracket champion reaches the **Grand final** unbeaten. (Abbreviated WB in prose; the canonical term is "Winners bracket.")
_Avoid_: treating the Winners bracket as the whole Bracket (it is one of two coupled trees); calling a first WB loss an **Elimination** (a first loss is a **Drop**, not an exit — Elimination in this glossary is the in-game last-life event, and a Tournament exit happens only on a **Team**'s second Match-level loss).

**Losers bracket**:
The lower of the two coupled trees in a **double-elimination** **Bracket**, populated by **Teams** that **Drop** from the **Winners bracket** on their first loss. A second loss here eliminates the Team from the Tournament. The Losers-bracket champion enters the **Grand final** carrying one loss. (Abbreviated LB; canonical term "Losers bracket.")
_Avoid_: confusing a Losers-bracket loss (Tournament exit) with a Winners-bracket loss (a **Drop**, second chance retained).

**Drop**:
The movement of a **Winners bracket** node's *loser* into a specific **Losers bracket** node slot — the double-elimination sibling of **Advancement** (which moves the *winner*). Each WB node has a Drop destination (LB node + slot) fixed at build time. The LG-02c first slice uses a **naive same-position drop** (the loser of WB-round-*r* position *i* drops into the matching LB slot by position, with **no** anti-rematch slot-folding) — simpler than the textbook anti-rematch map and accepted as a known limitation: a dropped Team may immediately replay one it just faced (anti-rematch folding is a deferred follow-up). A WB **Bye** produces no loser, so its Drop slot stays empty and collapses (a **Drop bye**).
_Avoid_: using "Drop" for the winner's move (that is **Advancement**); assuming a Losers-bracket node also Drops its loser (an LB loser is eliminated, it Drops nowhere); assuming anti-rematch folding (the first slice is a naive position drop).

**Grand final**:
The final stage of a **double-elimination** **Tournament**, between the **Winners bracket** champion (unbeaten) and the **Losers bracket** champion (one loss). Played as a **Bracket reset**: the first Grand-final **Series** (GF1) is contested; if the WB champion wins it the Tournament ends, but if the LB champion wins GF1 both Teams now carry one loss and a second, deciding Grand-final Series (GF2, the "reset") is played for the title. GF2 is built alongside GF1 at lock time and auto-resolves (never played) when the WB champion wins GF1.
_Avoid_: treating the Grand final as a single node (it is GF1 plus a conditional GF2 under **Bracket reset**); calling GF2 a "3rd-place match" (there is no separate 3rd-place node — double-elimination ranks 1st/2nd/3rd from the Grand final + the Losers-bracket final naturally).

**Bracket reset**:
The double-elimination **Grand final** rule that the **Winners bracket** champion must be beaten *twice* to lose the title: winning GF1 is enough for the WB champion (who arrived unbeaten), but the **Losers bracket** champion must win GF1 *and* the reset GF2. The mechanism that makes a Team's second loss — not its first — the elimination event all the way to the title.
_Avoid_: conflating **Bracket reset** with an **RNG** reset or a **Round**/**Match** replay (it is a conditional second **Grand final** Series, not a re-simulation of the same Matches).

**Series**:
The best-of-N set of **Matches** played at one **Bracket node** (LG-02b). Counted in **Matches**, never in **Rounds** and never as "games": a best-of-3 Series is up to **3 Matches**, won by the first **Team** to **clinch** 2 Match wins; best-of-5 is up to 5, clinch at 3. Each Match in the Series remains its own two-**Round** contest with the per-Match colour swap, so a Bo3 node simulates 4–6 Rounds. Because **Series length** is odd, a Series always produces a decisive winner — there is no Series-level tie-break (the tie-break operates per-**Match**). A **Bo1** Series (`series_length == 1`) is exactly the LG-02a single-Match node.
_Avoid_: counting a Series in **Rounds** or "games" (the unit is the **Match**); inventing a Series-level tiebreaker (odd N always clinches; ties are broken per-Match); playing dead-rubber Matches after a Team has clinched (the Series stops the moment the majority is reached).

**Series length**:
The odd integer N (1 / 3 / 5) fixing how many **Match** wins clinch a **Series** — `(N // 2) + 1` wins. **Clinch** = reaching `(N // 2) + 1` Match wins. Each **Bracket node** carries its own Series length, resolved at lock time from the Tournament's **Series escalation** ladder (LG-02b-2); LG-02b's single flat per-**Tournament** value is the special case where every round resolves to the same N.
_Avoid_: confusing **Series length** (Matches-to-win-a-node) with the fixed two **Rounds** per **Match**; treating an even N as valid (a Series must be decisive); assuming every node in a Tournament shares one Series length (it is per-**Bracket round** under **Series escalation**).

**Series escalation**:
A **Tournament**'s rule for letting **Series length** grow toward the **Final** — Bo1 early rounds, longer Series in the late rounds (the canonical "Bo1 early → Bo5 final"). Configured at create time and frozen at lock, anchored to **depth from the final** (not absolute **Bracket round** number, which is unstable while the participant field changes during setup). The ladder is expressed in four fixed slots regardless of field size: **Final** (depth 0), **Semifinals** (depth 1), **Quarterfinals** (depth 2), and **Earlier rounds** (depth ≥ 3, a catch-all covering every round before the quarterfinals). At lock, each node's `bracket_round` maps to a depth (`total_rounds − bracket_round`) and resolves its Series length from the matching slot. In **double-elimination** (LG-02c) the same four slots apply, but a node's depth is its distance to the **Grand final** rather than a single tree's final: GF1/GF2 are depth 0 (Final slot), the **Winners bracket** final and **Losers bracket** final are depth 1 (Semifinals slot), and so on — so the late stages of *both* coupled brackets escalate together.
_Avoid_: anchoring the ladder to absolute **Bracket round** numbers (round 3 is the final in a 4-team field but a semifinal in an 8-team field — depth-from-final is stable, round number is not); expecting per-(round, position) granularity (escalation is per **Bracket round** depth, applied uniformly across a round's nodes).

**Round robin**:
A **Tournament** **format** (LG-02c) in which every enrolled **Team** plays every other — a flat all-play-all with **no Advancement** and no tree, whose champion is the **Standings** leader after every game is played (not a bracket final). Implemented as **flat Bracket nodes**: the pairings are produced by reusing the **Season** `generate_schedule` circle method as a **double round-robin** by default (each pair meets twice — both legs of `generate_schedule`; LG-02x-3 also allows a single or a triple one, and a **Split pool** after it), one `BracketNode` per fixture with both team-slots fixed at lock time, `advances_to = None`, `series_length = 1` (every pairing a single **Bo1** **Match** — **Series escalation** does not apply, there is no final or depth), and `bracket_type = "round_robin"`. The champion and the live ranking reuse `matches/standings.py::compute_standings` (the same `league_points → round_wins → total_score → team-name` ladder a **Season** uses); the Tournament completes only when *every* node is resolved (not on the elimination "final node decided" rule — in a round-robin every node has `advances_to = None`). The detail page renders an N×N **crosstable** plus a Standings table, never a tree. Distinct from **single-/double-elimination** (results-contingent trees) and from the **Season** it borrows the pairing generator from (a Season has cumulative cross-Season **Standings** and a `generate_schedule` over enrolled Teams; a round-robin Tournament is a one-off standalone sandbox container).
_Avoid_: expecting **Advancement** / a tree / a bracket final in a round-robin (the champion is the **Standings** leader, decided after the last game); applying **Series escalation** or the **Bracket seed** node tiebreaker to it (every node is **Bo1**, and standings ties break on team name inside `compute_standings`, not on seed); treating reuse of `generate_schedule` as a violation of the **Bracket**-is-not-a-schedule rule (that rule forbids routing *advancement* through the deterministic path — round-robin has none); confusing the double round-robin's two **legs** of an A-vs-B pairing with the two game **Rounds** inside one **Match** (each leg is a full Match = two Rounds); assuming the round-robin **Standings** leader is always the Tournament champion (true for the standalone **Round robin** format, but in **Round robin → double elimination** the round-robin is only a **Seeding stage** — its standings *seed* the **Finals stage**, and the champion comes from the **Grand final**, not the standings).

**Round robin → double elimination**:
A two-stage **Tournament** **format** (`round_robin_double_elim`) combining a round-robin **Seeding stage** with a **double-elimination** **Finals stage**. Every enrolled **Team** plays one to three round robins, two by default (the **Round robin** format's flat `BracketNode` set, `bracket_type = "round_robin"`) whose final **Standings** rank — *not* its champion — **seeds** the Finals: the top `N_upper` ranked Teams start in the **Winners bracket**, the next `N_lower` start pre-dropped into the **Losers bracket**, and the remaining Teams are **eliminated** after the Seeding stage (they never enter the Finals). `N_upper` is a power of two (4 / 8 / 16), or every Team (LG-02x-3: the top seeds then get **Byes** when the field is not a power of two), and `N_lower` is either `0` (a plain top-`N_upper` double-elimination) or `N_upper / 2` (every **Losers bracket** round-1 node pairs one pre-seeded LB Team against one **Winners bracket** round-1 **Drop**per). The Finals **Bracket seed** is the round-robin standings rank (rank 1 = top WB seed), never the original talent **Seeding**. Because the Finals participants are *results-contingent* on the Seeding stage, the double-elimination **Bracket** is **not** built at lock time like every other format — it is built lazily the moment the last round-robin node resolves (the **deferred bracket build**, [ADR-0021](docs/adr/0021-double-elimination-bracket.md)); the Tournament stays `active` across the stage transition and the champion is crowned by the **Grand final** / **Bracket reset** exactly as in standalone double-elimination.
_Avoid_: calling the round-robin half a "Tournament" of its own (it is a **Seeding stage** — it crowns no one, it only ranks); seeding the Finals from the **talent Seeding** rather than the round-robin **Standings** rank; expecting the **Losers bracket** to be filled only by **Drops** (in this format `N_lower` Teams are *pre-seeded* into the LB before any Drop); expecting the Finals **Bracket** to exist at lock time (it is **deferred**-built when the Seeding stage ends).

**Split pool**:
An optional last part of a **Tournament**'s round-robin play (LG-02x-3): once every **Team** has played the full round robins, the **Standings** are cut into two pools and each pool plays one more round robin. The cut is either top half / bottom half or odd ranks / even ranks. Its Matches count in the same **Standings**, which then crown the champion (**Round robin**) or seed the **Finals stage** (**Round robin → double elimination**). Built when the last full round robin ends, as it depends on the results.
_Avoid_: "bracket" for a pool (no Advancement); restarting the **Standings** for it.

**Tournament template**:
A past real event (e.g. Internationals 2026) shipped with the app, holding its format, **Teams** and **Players** as LFstats recorded them, from which a new **Tournament** is created in one step (LG-02x-3).
_Avoid_: confusing it with a **League template** (settings for a **League**, no real Teams) or with `team_assembly == "preset"` (a Tournament built from chosen Teams).

**Swiss**:
A **Tournament** **format** (`swiss`, LG-02c) in which every enrolled **Team** plays a fixed number of **Swiss rounds** — far fewer than a full **Round robin** — being **paired each round against a similarly-ranked Team it has not yet faced**, with the champion the **Standings** leader after the last round (no bracket final). The number of rounds defaults to ⌈log₂(N)⌉ (admin-overridable, clamped to `[1, N−1]`) and is frozen at lock; **N must be even** (an odd field is rejected at lock — there are no **Byes** in Swiss, a deliberate divergence from chess Swiss). Like **Round robin** it is a flat, edge-less **Bracket** of `BracketNode`s (`bracket_type = "swiss"`, `series_length = 1` — every pairing one **Bo1** **Match**, no **Series escalation**, `advances_to = None`), but unlike every other format **its nodes are not all built at lock**: only **round 1** is built at lock (seed-based "fold" pairing — sort by **Bracket seed**, split in half, pair `1 vs N/2+1`, `2 vs N/2+2`, …), and each later round is **deferred**-built the moment the previous round's last node resolves (the recurring analogue of the RR→DE **deferred bracket build**), pairing from the *current* **Standings** by a greedy ranked sweep (walk the ranked list top-down, pair each unpaired Team with the next unpaired Team it has not played; if avoiding a rematch is impossible for the trailing Teams, allow the rematch). There are **no draws** — `break_tie` forces a winner on every **Match** (consistent with **Round robin**), so `league_points` are purely `3·wins`. The champion and the displayed Swiss table are ranked by a **Buchholz**-augmented ladder (below), *not* `compute_standings`' built-in ladder. The Tournament completes (crowns the **Standings** leader) only when the last node of the last Swiss round resolves.
_Avoid_: expecting **Advancement** / a tree / a bracket final (the champion is the **Standings** leader after a fixed number of rounds); building all Swiss rounds at lock (only round 1 is built at lock — later rounds are results-contingent and **deferred**); supporting odd N or **Byes** (Swiss is even-N-only here, rejected at lock); expecting draws (every Match is W/L via `break_tie`, like **Round robin**); ranking the Swiss table by the plain `compute_standings` ladder (Swiss inserts **Buchholz** as the first tiebreak — see below); confusing a **Swiss round** (one full set of simultaneous pairings, a `bracket_round` tier) with a game **Round** (the 15-min `GameRound` unit) or a **Series** (Swiss is always Bo1).

**Buchholz**:
The Swiss strength-of-opponent tiebreaker — a **Team**'s Buchholz score is the **sum of its opponents' final `league_points`** across every **Swiss round** it played (plain Buchholz; not median-Buchholz or Sonneborn-Berger). It rewards a Team that earned its points against a tougher field. Swiss ranking (table + champion) uses the full ladder `league_points desc → Buchholz desc → round_wins desc → total_score desc → team_name asc` — i.e. points first, then Buchholz, then `compute_standings`' own residual tiebreaks for full determinism. Because `compute_standings` is a frozen shared pure module (a **Season** / **Round robin** consume it unchanged), Buchholz is computed in a *separate* Swiss-only re-rank layer that takes the `compute_standings` rows **plus** the played-pairs opponent graph and re-sorts; the base module is never touched.
_Avoid_: applying Buchholz to **Round robin** or **Season** **Standings** (it is Swiss-only — RR/Season keep the plain `compute_standings` ladder); using a median/Sonneborn-Berger variant (plain sum-of-opponents'-points only); expecting Buchholz to see draw points (there are no draws — opponents' `league_points` are always `3·wins`).

**Player pool**:
The set of individual **Players** registered to a **player-pool Tournament** — a Tournament whose participants are *Players*, not pre-built **Teams**. The system assembles the Teams (the pool is registered first, Teams come second), so a player-pool Tournament inverts the LG-02a assumption that a participant *is* a Team. Intake mirrors the Team-intake of the elim/RR formats but at Player granularity: **select existing** Players (the global Players list / free-agent pool), **generate** fresh Players (LG-00 `player_generator`), or **CSV import** a roster of Players (LG-00b reuse). Its Teams are built by the **Player-pool draw** (named **Random Draw** when played as RR→DE); the **Trios** and **Duos** formats group it into **Sub-groups** instead.
_Avoid_: treating a player-pool Tournament's participants as **Teams** (they are **Players** — the Teams are *produced* by the **Draw**, not registered); confusing the Player pool with the per-League **Free Agents Team** (the pool is a registration set for one Tournament, not a standing roster container).

**Sub-group**:
Three **Players** (a *trio*) or two (a *duo*) who stay together for a whole **Trios** or **Duos** **Tournament**, and the thing that is ranked and wins it. Two trios or three duos make a side of six, with other partners every **Match**. Everyone plays every **Role**: a trio fills Commander + both Scouts or Heavy + Medic + Ammo, a duo Commander + Heavy, both Scouts or Medic + Ammo, a different set each **Round** of a Match. The table counts the 6-point **Match score**, then Match wins, then the Sub-group's own points; its leader is the champion, with no finals. Sub-groups are registered by hand, drawn from the **Player pool**, or both.
_Avoid_: calling it a **Team** (its side changes every Match; the side is a marked draw Team); "bracket" for its Matches; confusing it with a **Split pool**.

**Drawn-team membership** (cross-tournament Player sharing):
A **Player** may belong to many **drawn Teams** across **different** Tournaments at once, but **never two Teams in the same Tournament**. The single `Player.team` FK is **not** the drawn-team membership mechanism — the durable membership is the **`TournamentPlayerEntry`** (its `unique(tournament, player)` enforces the one-team-per-Tournament rule), and a drawn Team merely *references* its (possibly borrowed) Players through its **slot** FKs. The Draw therefore **does not reassign `Player.team`** — a selected Player keeps their home / free-agent team, and generated / CSV-imported pool Players are created on the **Free Agents Team**. Because of this, the "all slot Players belong to this Team" **Roster** rule is **relaxed for draw Teams only** (the duplicate-Player and Role-distribution rules still apply); `PlayerRoundState` rows reference the real Player, so a draw Tournament's games merge into that Player's unified career stats.
_Avoid_: reassigning `Player.team` onto the drawn Team (it stays the Player's home/free-agent team — sharing across Tournaments depends on not moving it); relying on the `player.team_id == team.pk` roster check for draw Teams (it is deliberately relaxed there); letting one Player land on two drawn Teams of the same Tournament (forbidden — guaranteed by `TournamentPlayerEntry`'s uniqueness and the one-Player-per-Tier-slot Draw).

**Player-pool draw**:
A way of assembling a Tournament's **Teams**: a **Player pool** is split into **6 Tiers** by talent and drawn into skill-balanced Teams (one Player per Tier per Team), with **Roles assigned dynamically per Round**. It is a *team-assembly* choice, independent of the Tournament's **format** — a Player-pool draw can be played as any of the five formats. The alternative is a **preset** Tournament, whose participants are pre-built Teams.
_Avoid_: calling every Player-pool draw a **Random Draw** (that name is reserved for the RR→DE case); treating it as a format (the format is chosen separately).

**Random Draw**:
A **Player-pool draw** played as **round robin → double elimination** — the one combination that carries this name. Any other format over a drawn pool is just a Player-pool draw in that format. It assembles a **Player pool** into skill-balanced **Teams** by **Tier** and then assigns **Roles dynamically per Round**. The pool (size a multiple of 6, yielding ≥ 4 Teams) is split into **6 Tiers** by talent; each drawn Team takes exactly one Player per Tier (so every Team has one top-Tier player, one second-Tier player, …) — the **Draw**. The Draw runs in `setup` (reviewable / re-rollable / hand-editable), persists the **drawn Teams**, and `lock_and_build` then builds the RR→DE **Bracket** over them. Distinct from the elim/RR/Swiss formats, whose participants are pre-built Teams with fixed **Rosters**.
_Avoid_: calling the Draw "random" in the shuffle sense (it is **Tier-balanced** — one Player per Tier per Team, deliberately *not* a flat shuffle); assuming a drawn Team's **Roles** are fixed on its **slot** FKs (Roles are re-assigned every **Round** — the stored slots are transient, see **Role assignment mode**); expecting a new Tournament **state** (the Draw lives inside the existing `setup` window).

**Tier**:
One of **6 skill bands** the **Player pool** of a **Random Draw** Tournament is split into (by `overall_rating` descending, chunked into 6 equal bands of `team_count = N/6` Players each). Each **drawn Team** takes exactly one Player per Tier, so the Teams are skill-balanced. A Player's Tier is fixed for the Tournament and drives **per-tier Role assignment** (the **Role assignment mode**).
_Avoid_: confusing a **Tier** (a skill band of the player pool, sized `N/6`) with the 6 **Role** slots of a Team (a Tier maps *to* a role each Round, but is not itself a role); confusing a Tier with a **Bracket seed** (the Tier balances *team composition*; the seed ranks *teams* in the Bracket).

**Role assignment mode**:
A **Random Draw** Tournament's rule for assigning the 6 **Roles** (commander / heavy / scout / scout / medic / ammo) to a drawn Team's 6 **Tier** Players, **re-drawn every Round** (the 2 Rounds of a **Match** get independent assignments; tournament sims are non-deterministic so the Role draw consumes a fresh RNG, no SIM-07/08 contract). Fixed at create time as one of two modes: **random** — each Team independently shuffles its Tier players into the 6 role slots; **per-tier matched** — one Tier→Role mapping is drawn per Round and applied to **both** Teams in the Match, so equal-Tier Players face off in the same Role (skill-matched per-Role matchups).
_Avoid_: storing the per-Round Roles as the drawn Team's standing **Roster** (the slot FKs are overwritten each Round — the durable truth is the (Player, Tier) membership); applying **per-tier matched** mode across Teams that are not the two in the current Match (the mapping is shared only by the Match's two opponents).

## Relationships

- An **Account** is the **Manager** of zero or more **Ownership roots** (**Team**, **League**, **Tournament**, sandbox **Match**, standalone **Round**); every other row derives its Manager by traversing its parent FK.
- A **Match** has exactly two **Rounds**; a **Round** belongs to one **Match** (or stands alone).
- A **Team** fields a six-player **Roster**; each **Player** has one **Role** for the round.
- A **Shot** may become a **Hit**; a **Hit** on a valid enemy is a **Tag**; a **Hit** that empties **Shields** is a **Down**; losing the last **Life** to a Down is **Elimination**.
- A **Down** starts the **Respawn cooldown** = **Not-targetable window** then **Reset window**.
- Scoring accrues **SP**; spending **SP** activates a **Special** (**Nuke** for Commander, **Rapid Fire** for Scout).
- A **Round** runs on an **Arena map** (→ **Cells**, **Sight lines**, **Bases**, **Elevation**) or on the **3-zone fallback**.
- **LOS** between **Cells** gates **Tag** eligibility; **Movement adjacency** (≠ LOS) gates stepping between cells.
- A **Player** picks an **Action** by **Weight** and, unless **stationary**, **Advances** each tick along its committed **Goal cell** (held under **Goal commitment**; reactive overrides — nuke-reaction, a **Resupply visit**'s goal, score-broadcast seek-medic — bypass the commitment and may set a fresh Goal cell every tick); **Player memory** informs goal selection. The **only_move** Action doubles that tick's Advance. The path of cells walked accumulates into the player's **Movement trail**.
- A **Hold**ing player is in **Overwatch** and **Stationary**: any enemy entering or **Advancing** through its **Line of sight** draws a pre-emptive **Overwatch shot** (a full **Shot**, distinct from a **Reaction shot**).

## Example dialogue

> **Dev:** "When a Heavy tags a Scout, does the Scout lose a life?"
> **Domain expert:** "Only if it's a **Down** — the **Hit** has to take **Shields** to zero. A Heavy always Downs in one Hit, so yes for a Heavy. For a Scout attacker it usually takes several **Hits** first; each Hit is still a **Tag** and scores, but only the Hit that empties shields is the Down."
> **Dev:** "And losing that life eliminates them?"
> **Domain expert:** "No — a **Down** costs one **Life** and starts the **Respawn cooldown**. **Elimination** is only when the *last* life goes."

## Flagged ambiguities

- **“owner” (a login) vs **Owner** (the fictional boss)** — resolved 2026-09-03 by the UX-01 grill: PLAN.md’s “only team owners can edit their teams” means the **Account** held in the row’s `manager` FK, i.e. the **Manager**. The domain **Owner** ([ADR-0026](docs/adr/0026-manager-firing-owner-mood.md), `OwnerEvaluation`, `owner_mood.py`) is the fictional boss who judges and fires the Manager and is never a login. “Owner” is not the word for an Account, and the career-mode Owner terms were deliberately **not** renamed.
- **“users see what they created” vs “read-only access to others”** — resolved 2026-09-03 by the UX-01 grill: PLAN.md’s second clause is **wrong** and is struck. Cross-Account access is refused outright — an **Account** sees only its own rows plus **Unmanaged rows**; another Account’s row is neither listed nor readable. A future “shareable” marker is deliberately deferred; do not build read-only cross-Account views on the strength of the old PLAN wording.
- **"team_elimination" event** — `GameEvent.EVENT_TYPES` declares a `team_elimination` choice, but the simulator **never emits it** (it is dead since at least the BatchSim consolidation). Resolved 2026-05-21 by RV-02: the **team Elimination Highlight** is derived from `GameRound.red_team_eliminated` / `blue_team_eliminated` + `eliminated_at`, **not** from a `team_elimination` event row. Do not assume a `team_elimination` `GameEvent` exists; do not resurrect it for RV-02 (out of scope).
- **"point swing" vs "scoring burst"** — resolved 2026-05-21 by RV-02: the "largest 30-second point swing" **Highlight** flags the gross **Scoring burst** (most points by *one* Team in any 60-tick window), **not** the largest change in the red−blue lead/differential. "Swing" was ambiguous; the chosen meaning is the scoring run, not a momentum reversal.

- **"zone"** — used loosely for the red/neutral/blue classification, the `zone_size` granularity, the legacy `current_zone`/`zone_fallback` field, and arbitrary map regions. Resolved: **Zone** = the red/neutral/blue territorial classification *only*; the playable grid unit is a **Cell**; `zone_size` is **Zone size** (cell granularity), not a Zone.
- **"tag" vs "hit" vs "shot"** — resolved: **Shot** = firing once; **Hit** = a Shot that connects; **Tag** = a Hit on a valid enemy that scores. Do not use "tag" for the act of firing or for any Hit.
- **"down" vs "eliminate" / "kill"** — resolved: a **Down** costs one **Life** (shields to zero); **Elimination** is losing the last life. "Kill" is not domain language.
- **"special"** — resolved: **Special** = the role ability (Nuke / Rapid Fire); **Special points (SP)** = the charge resource; "use_special" / activating the special = spending SP to trigger the ability.
- **"round" vs "match" vs "game"** — resolved: a **Match** is the two-round contest; a **Round** is one 15-minute simulation; "game" is informal and should be avoided in favour of **Round**.
- **"seed" vs "state"** — resolved 2026-05-15 by SIM-07: the project persists an **RNG seed** (a small integer passed to `random.seed()`), *not* an **RNG state** (`random.getstate()` snapshot). `GameRound.rng_seed` is genuinely a seed. Do not call a getstate() tuple a "seed"; do not try `random.seed()` on a state tuple. Decision and rejected alternatives recorded in [docs/adr/0005-rng-seed-not-state-for-replay.md](docs/adr/0005-rng-seed-not-state-for-replay.md).
- **"side / colour swap" vs "side alternation"** — resolved 2026-05-15 by SIM-08: the per-**Match** colour swap (red/blue flip between the *two Rounds of one Match*) and **Side alternation** (flip between the *independent single Rounds of one Batch run*) are different mechanisms — do not conflate. Batch aggregate keys are **team-position keyed**, not side-keyed; the reproducible unit of a batch game is *(RNG seed, **Orientation**)*. Decision and rejected alternatives (seed-derived parity; persist-only) recorded in [docs/adr/0006-batch-side-alternation.md](docs/adr/0006-batch-side-alternation.md).
- **"seconds_active stores ticks vs seconds"** — re-resolved 2026-05-15 by TIME-01 (supersedes the earlier "stores seconds" resolution): the uptime fields are renamed `ticks_*` and store **ticks**; the survived sentinel is `1801`; `GameEvent.timestamp`, constructor args, and the REST API are all ticks. Seconds are a display-only `÷2` at HTML/CLI output. Decision and the API-returns-ticks consequence recorded in [docs/adr/0001-time-unit-seconds-now-tick-native-later.md](docs/adr/0001-time-unit-seconds-now-tick-native-later.md).
- **"path caching is behaviour-neutral"** — resolved 2026-05-17 by MOVE-02: goal-keyed A* path caching is **not** free of behavioural change. A grid has many equal-cost shortest paths; the pre-MOVE-02 per-tick recompute could re-pick among them ("wobble"), a goal-keyed cache commits to one route (**Path commitment**). Both are fully deterministic (`astar_path` heap orders on int tuples, PYTHONHASHSEED-independent; serial == parallel holds either way), but they produce different cell sequences ⇒ different seeded games. MOVE-02's contract is *internal* determinism, **not** identity to pre-MOVE-02 games; the delta is absorbed by the already-pending post-MOVE-01 Score Calibration re-baseline (no new obligation). The PLAN.md "no behavioural change / identical games" wording was contradictory and is superseded. Goal-recompute throttling is a separate *behavioural* perf lever, resolved 2026-05-20 by MOVE-04 — see the **"Goal cell is recomputed every tick"** entry below and [docs/adr/0010-goal-commitment-via-tick-cadence-throttling.md](docs/adr/0010-goal-commitment-via-tick-cadence-throttling.md) (**Goal commitment**); `hold`/overwatch is split to MOVE-03. Decision and rejected alternatives in [docs/adr/0008-path-commitment-via-goal-keyed-cache.md](docs/adr/0008-path-commitment-via-goal-keyed-cache.md).
- **"move" / `change_zone` / Advance** — resolved 2026-05-17 by MOVE-01: movement is **decoupled** from the weighted **Action**. Every non-**Stationary** player **Advances** toward their **Goal cell** every tick (formerly movement only happened when the weighted roll picked `change_zone`, so zero-`change_zone`-weight roles never moved). The legacy `change_zone` Action is renamed **only_move** and now only *doubles* that tick's Advance distance — it no longer gates movement. **Stationary** = hiding or capturing a **Base** (MECH-23 later narrowed hiding to the cell a **Hide** chose; see **Stationary**). Cells stepped through accumulate into a per-player **Movement trail**. Do not call movement an Action, and do not read `only_move` as "the action that makes you move" (every tick moves). Recorded in [docs/adr/0007-movement-decoupled-from-action.md](docs/adr/0007-movement-decoupled-from-action.md).
- **"Goal cell is recomputed every tick"** — resolved 2026-05-20 by MOVE-04 (supersedes the pre-MOVE-04 every-tick recompute wording in the **Goal cell** entry). The `choose_goal_cell` cascade splits into a *reactive* layer that **does** fire every tick (steps 0/1/1b — nuke-reaction, critical-resource lives/shots ≤ 30% (since CAL-03 a **Resupply visit**'s goal), score-broadcast seek-medic) and a *steady-state positioning* layer that is held under **Goal commitment** between recomputes (steps 2/3/4 — action-driven, Mode positioning, enemy-base default), cadence `GOAL_RECOMPUTE_PERIOD_TICKS = 4` ticks (2 s). **Force-recompute triggers** beyond the cadence: {round start (no prior commitment), Goal cell reached, exiting **Stationary** (hide/hold → not), a reactive override firing, **Down**/respawn iff the committed goal came from action-driven targeting — positioning goals survive a Down because the player keeps **Advancing** through the **Respawn cooldown**}. Phase is **expiry-based** (`expires_at_tick = tick + N` set on each recompute), not `tick % N == 0` — load is naturally staggered per-player without hashing. **`BatchSimulator` only**; consumes **no RNG** so the SIM-07/SIM-08 contract (serial == parallel, faithful **Replay**) holds in form, but deliberately changes which goals are held between recomputes ⇒ seeded games differ from pre-MOVE-04, folded into the same pending post-MOVE-01 Score Calibration re-baseline as MOVE-02 / MOVE-03 (no new obligation). Decision and rejected alternatives (per-role N, map-size-scaled N, whole-cascade throttle including reactive overrides, `tick % N == 0` global phase, source-blind Down-clear, reusing `_path_cache[0]` instead of a dedicated `_committed_goal` field) recorded in [docs/adr/0010-goal-commitment-via-tick-cadence-throttling.md](docs/adr/0010-goal-commitment-via-tick-cadence-throttling.md).
- **"hold" vs "hide"; "Overwatch shot" vs "Reaction shot"** — resolved 2026-05-18 by MOVE-03: **Hold** is a new 9th **Action** (a carried-over, **Stationary** posture like hide, also force-cleared on **Down**/respawn) that puts the player in **Overwatch**; an enemy entering or **Advancing** through the holder's **Line of sight** draws a pre-emptive **Overwatch shot**. An **Overwatch shot** is a full **Shot** (consumes a Shot, normal hit roll, can **Tag**/**Down**, chains a **Follow-up shot**, provokes a victim **Reaction shot**) but is **not** a **Reaction shot**: a Reaction shot requires a prior enemy Shot at the defender, an Overwatch shot fires *first*. **Hide** seeks a low-LOS cell to avoid being seen; **Hold** watches a sightline to shoot. Overwatch *resolution* (traversed-cell LoS check via the path-commitment cache) lives on **`BatchSimulator`** (the sole engine post-SIM-09). The legacy RBS *was* a Stationary no-op for `hold`; SIM-09 removed it. Behavioural change ⇒ folds into the already-pending post-MOVE-01 Score Calibration re-baseline (no new obligation). Decision and rejected alternatives recorded in [docs/adr/0009-hold-overwatch.md](docs/adr/0009-hold-overwatch.md).
- **"two simulation engines"** — resolved 2026-05-20 by SIM-09 (supersedes the pre-SIM-09 [ADR-0002](docs/adr/0002-two-simulation-engines.md) two-engines decision). The project now has a single engine, **`BatchSimulator`**. Mechanics that were previously duplicated between RBS and BatchSim via the duck-typed `sim_helpers/` interface are now single-sourced; the view path (`create_match`, `create_single_round`, batch + save) all go through `BatchSimulator`. `BatchSimulator` gained `simulate_match` / `simulate_single_round_detailed` / an extended `_flush_to_db(..., match, round_number, arena_map, zone_size)` to absorb RBS's view-path responsibilities; the per-Match colour swap is preserved by argument-order swap in `simulate_match` (round 2 args reversed; `match.red_round2_points = round2.blue_points`) and is **distinct from SIM-08 Orientation** (batch-only `run` / `save_games`). The five former `ResourceBasedSimulator.@staticmethod` map-loading helpers move to `matches/sim_helpers/map_loader.py` as free functions (`load_map_context`, `resolve_map_data`, `build_movement_ctx`, `zone_from_cell`, `build_spawn_assignments`); behaviour and signatures unchanged. Decision and the cascade of "RBS-only" / "BatchSim-only" caveats in other GLOSSARY.md entries collapsing to plain statements recorded in PLAN.md SIM-09 note and [ADR-0002](docs/adr/0002-two-simulation-engines.md) (superseded).