# SPDX-License-Identifier: GPL-3.0-only
"""Expected spend for repeatable crafting policies on the player's existing item."""

import math
import random
from bisect import bisect_left
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from itertools import combinations

from poe2brain.crafting.planner import CraftingPlanner
from poe2brain.crafting.pool import CraftingMod, CraftingState, exact_three_choice_unveil_prob
from poe2brain.models.common import AffixSide
from poe2brain.models.items import ItemRarity

PREFIX, SUFFIX = AffixSide.PREFIX, AffixSide.SUFFIX
NORMAL, MAGIC, RARE = ItemRarity.NORMAL, ItemRarity.MAGIC, ItemRarity.RARE
ANNUL = "Orb of Annulment"
SIDE_ANNUL = {PREFIX: "Omen of Sinistral Annulment", SUFFIX: "Omen of Dextral Annulment"}


def absorption_values(rows):
    """Eliminate states using positive exit masses, even for very rare six-affix goals.

    Each row holds (one-step spend, probability of completion, next-state masses).
    A closed reachable class makes completion cost undefined.
    """
    costs = [r[0] for r in rows]
    exits = [r[1] for r in rows]
    edges = [dict(r[2]) for r in rows]
    divisor = [0.0] * len(rows)
    for j in reversed(range(len(rows))):
        edges[j].pop(j, None)
        leave = exits[j] + sum(edges[j].values())
        if leave <= 0:
            return None
        costs[j] /= leave
        divisor[j] = leave
        for i in range(j):
            weight = edges[i].pop(j, 0)
            if not weight:
                continue
            costs[i] += weight * costs[j]
            scale = weight / leave
            exits[i] += scale * exits[j]
            for k, p in edges[j].items():
                edges[i][k] = edges[i].get(k, 0) + scale * p
    for j in range(len(rows)):
        costs[j] += sum(p * costs[k] for k, p in edges[j].items()) / divisor[j]
    return costs if all(map(math.isfinite, costs)) else None


def budget_percentiles(samples, rate):
    """Sample complete crafts. Exclude the entire estimate if the tail is censored."""
    rng = random.Random(17383)
    paths = []
    for i, branches in enumerate(samples):
        loops = [(p, c) for p, j, c in branches if j == i]
        leave = sum(p for p, j, _ in branches if j != i)
        loop_cost = (
            loops[0][1]
            if loops
            and not isinstance(loops[0][1], tuple)
            and all(c == loops[0][1] for _, c in loops)
            else None
        )
        if loop_cost is not None and leave > 0:
            branches = [(p / leave, j, c) for p, j, c in branches if j != i]
        else:
            loop_cost = None
        weights = []
        total = 0.0
        for p, _, _ in branches:
            total += p
            weights.append(total)
        paths.append((min(1.0, leave), loop_cost, branches, weights, total))
    spend = []
    remaining = 400_000
    for _ in range(1000):
        i = 0
        cost = 0.0
        while i != -1:
            remaining -= 1
            if remaining <= 0:
                return None
            leave, loop_cost, branches, weights, total = paths[i]
            if loop_cost is not None and 0 < leave < 1:
                cost += int(math.log1p(-rng.random()) / math.log1p(-leave)) * loop_cost
            _, i, click = branches[bisect_left(weights, rng.random() * total)]
            if isinstance(click, tuple):
                base, price, chance = click
                repeats = 0 if chance >= 1 else int(math.log1p(-rng.random()) / math.log1p(-chance))
                click = base + price * (1 + repeats)
            cost += click
        spend.append(cost / rate)
    spend.sort()
    return {f"p{p}": spend[10 * p - 1] for p in (50, 80, 95)}


@dataclass
class Click:
    names: tuple
    cost: float
    rarity: ItemRarity
    # (kept IDs after removal, incoming target ID, unwanted affix side, desecrated junk)
    outcomes: dict
    progress: float
    loss: float
    frees: float = 0


class PolicyCosts:
    def __init__(self, pool, initial, specs, market=None):
        self.pool = pool
        self.initial = initial
        self.specs = specs
        self.materials_only = market is None
        self.prices = market["prices"] if market is not None else {}
        self.rate = market["ex_per_chaos"] if market is not None else 1
        self.objective = "total_units" if self.materials_only else "expected_chaos"
        self.mods = {m.mod_id: m for m in initial.mods}
        self.targets = {}
        self.canonical = {}
        self.rolls = {}
        self.clicks = {}
        self.cleanups = {}
        self.chaos_repairs = {}
        self.missing_prices = set()
        self.quantiles = None
        for i, spec in enumerate(specs):
            groups = {}
            for mod in spec.matching_entries:
                # These policies omit Whittling: retained tiers with identical
                # blocking behaviour can be collapsed without changing transitions.
                signature = (
                    mod.affix_side,
                    mod.families,
                    mod.adds_tags,
                    mod.source_pool == "desecrated",
                    "Mark of the Abyssal Lord" in mod.stat_text,
                )
                key = groups.setdefault(signature, mod.mod_id)
                self.canonical[mod.mod_id] = key
                self.targets[key] = i
                self.targets[mod.mod_id] = i
                self.mods.setdefault(key, CraftingMod.from_entry(mod))
        self.start = initial.rarity, tuple(sorted(m.mod_id for m in initial.mods))
        self.planner = CraftingPlanner(pool)
        self.all_ids = {mid for s in specs for mid in s.matching_mod_ids}

    def count(self, ids):
        return len({self.targets[k] for k in ids if k in self.targets})

    def state(self, rarity, ids):
        return CraftingState(
            self.initial.base, self.initial.ilvl, rarity, [self.mods[k] for k in ids]
        )

    def cost(self, names):
        if self.materials_only:
            return len(names)
        if missing := (set(names) - self.prices.keys()):
            self.missing_prices.update(missing)
            return None
        return sum(self.prices[name] for name in names)

    def rolls_for(self, rarity, ids, floor, side):
        key = (rarity, ids, floor, side)
        if key not in self.rolls:
            rows = self.pool.eligible_pool(
                self.state(rarity, ids),
                target_rarity=rarity,
                min_mod_level=floor,
                side_constraint=side,
            )
            grouped = defaultdict(float)
            for mod, weight in rows:
                mid = self.canonical.get(mod.mod_id)
                grouped[mid, None if mid else mod.affix_side, False] += weight
            total = sum(grouped.values())
            self.rolls[key] = {k: w / total for k, w in grouped.items()}
        return self.rolls[key]

    def reveal(self, ids, lever, omens, side):
        boss = next((o.omen_boss_constraint for o in omens if o.omen_boss_constraint), None)
        rows = self.pool.eligible_pool(
            self.state(RARE, ids),
            source_pool="desecrated" if boss else "desecrated_combined",
            target_rarity=RARE,
            side_constraint=side,
            min_mod_level=lever.min_mod_level_floor or 1,
            boss_tag=boss,
        )
        priority = defaultdict(set)
        for mod, _ in rows:
            if mod.source_pool == "desecrated" and mod.mod_id in self.canonical:
                priority[self.canonical[mod.mod_id]].add(mod.mod_id)
        if not priority:
            return {}
        hits = set()
        result = {}
        prev = 0.0
        for mid, group in priority.items():
            hits.update(group)
            prob = exact_three_choice_unveil_prob(rows, hits)
            result[mid, None, False] = max(0.0, prob - prev)
            prev = prob
        # On a miss choose a prefix if offered. Echoes rerolls only after no hit.
        prefix = {m.mod_id for m, _ in rows if m.affix_side == PREFIX}
        prefix_or_hit = exact_three_choice_unveil_prob(rows, hits | prefix)
        echoes = any(o.name == "Omen of Abyssal Echoes" for o in omens)
        if echoes:
            result = {k: p * (2 - prev) for k, p in result.items()}
        last = 1 - prev if echoes else 1.0
        result[None, PREFIX, True] = max(0.0, prefix_or_hit - prev) * last
        result[None, SUFFIX, True] = max(0.0, 1 - prefix_or_hit) * last
        return result

    def candidates(self, key):
        if key in self.clicks:
            return self.clicks[key]
        rarity, ids = key
        state = self.state(rarity, ids)
        have = self.count(ids)
        missing = {
            mid
            for spec in self.specs
            if not spec.is_satisfied_by(state)
            for mid in spec.matching_mod_ids
        }
        actions = []
        variants = self.pool.forced[state.base.poe2db_slug]
        pairs = self.planner._candidate_action_pairs(state, missing)
        if rarity != NORMAL and any(
            k not in self.targets and not self.mods[k].fractured for k in ids
        ):
            pairs.extend((ANNUL, om) for om in ([], [SIDE_ANNUL[PREFIX]], [SIDE_ANNUL[SUFFIX]]))
        for name, omen_names in pairs:
            if name in ("Orb of Alchemy", "Fracturing Orb") or "Omen of Whittling" in omen_names:
                continue
            if len(variants.get(name, {})) > 1:
                continue
            names = (name, *omen_names)
            cost = self.cost(names)
            if cost is None:
                continue
            lever = self.pool.resolve_lever(name)
            if lever.max_item_level and state.ilvl > lever.max_item_level:
                continue
            omens = [self.pool.resolve_lever(o) for o in omen_names]
            side = next((o.omen_side_constraint for o in omens if o.omen_side_constraint), None)
            newrarity = rarity
            if "Transmutation" in name:
                newrarity = MAGIC
            elif "Regal" in name or lever.category == "essence":
                newrarity = RARE
            bone = lever.category == "bone"
            forced = lever.category in ("essence", "alloy", "perfect_or_corrupted_essence")
            removes = (
                name == ANNUL
                or "Chaos Orb" in name
                or lever.category in ("perfect_or_corrupted_essence", "alloy")
            )
            if bone and (
                not any(
                    m.source_pool == "desecrated" and m.mod_id in missing
                    for s in self.specs
                    for m in s.matching_entries
                )
                or state.has_desecrated
            ):
                continue
            if bone and state.has_abyss_mark:
                indices = [
                    i for i, m in enumerate(state.mods) if m.is_abyss_mark and not m.fractured
                ]
            elif removes or (
                bone
                and (
                    not state.has_open_prefix()
                    and not state.has_open_suffix()
                    or side == PREFIX
                    and not state.has_open_prefix()
                    or side == SUFFIX
                    and not state.has_open_suffix()
                )
            ):
                indices = self.pool._removable_indices(state, side_constraint=side)
            else:
                indices = [None]
            if not indices:
                continue
            outcomes = defaultdict(float)
            progress = loss = frees = 0.0
            for i in indices:
                kept = ids if i is None else ids[:i] + ids[i + 1 :]
                if name == ANNUL:
                    rolls = {(None, None, False): 1.0}
                elif forced:
                    entry = self.pool._lookup_forced_mod_entry(state.base, lever)
                    st = self.state(newrarity, kept)
                    if (
                        not entry
                        or entry.mod_id not in missing
                        or entry.required_level > state.ilvl
                    ):
                        break
                    fits = (
                        st.has_open_prefix() if entry.affix_side == PREFIX else st.has_open_suffix()
                    )
                    if not fits or set(entry.families) & st.blocked_families():
                        # The published model does not define this failed forced swap.
                        break
                    rolls = {(self.canonical[entry.mod_id], None, False): 1.0}
                elif bone:
                    rolls = self.reveal(kept, lever, omens, side)
                else:
                    rolls = self.rolls_for(
                        newrarity, kept, lever.min_mod_level_floor or 1, None if removes else side
                    )
                if not rolls:
                    break
                for (mid, junk, desec), p in rolls.items():
                    if p <= 0:
                        continue
                    dest = tuple(sorted((*kept, mid))) if mid else kept
                    prob = p / len(indices)
                    after = self.count(dest)
                    progress += prob * (after > have)
                    loss += prob * (after < have)
                    if name == ANNUL and ids[i] not in self.targets:
                        frees += prob
                    outcomes[dest, junk, desec] += prob
            else:
                if progress or frees or newrarity != rarity:
                    actions.append(
                        Click(names, cost, newrarity, dict(outcomes), progress, loss, frees)
                    )
        # A blank rare, or a magic item about to become rare, needs an expendable
        # modifier for a perfect essence/alloy. Keep the guaranteed setup roll.
        if rarity != NORMAL and not any(not self.mods[k].fractured for k in ids):
            setup = "Regal Orb" if rarity == MAGIC else "Exalted Orb"
            st = self.state(RARE, ids)
            if self.rolls_for(RARE, ids, 1, None):
                for name, entries in variants.items():
                    if len(entries) != 1 or not missing.intersection(entries):
                        continue
                    lever = self.pool.resolve_lever(name)
                    if lever.category not in ("perfect_or_corrupted_essence", "alloy"):
                        continue
                    m = next(iter(entries.values()))
                    if (
                        m.required_level > st.ilvl
                        or lever.max_item_level
                        and st.ilvl > lever.max_item_level
                    ):
                        continue
                    if set(m.families) & st.blocked_families() or not (
                        st.has_open_prefix() if m.affix_side == PREFIX else st.has_open_suffix()
                    ):
                        continue
                    names = (setup, name)
                    cost = self.cost(names)
                    if cost is not None:
                        dest = tuple(sorted((*ids, self.canonical[m.mod_id])))
                        actions.append(
                            Click(names, cost, RARE, {(dest, None, False): 1.0}, 1.0, 0.0)
                        )
        self.clicks[key] = actions
        return actions

    def cleanup(self, ids, side, desec, directed):
        key = ids, side, desec, directed
        if key in self.cleanups:
            return self.cleanups[key]
        eligible = [k for k in ids if not self.mods[k].fractured]
        choices = [((ANNUL,), eligible)]
        if directed:
            choices.append(
                (
                    (ANNUL, SIDE_ANNUL[side]),
                    [k for k in eligible if self.mods[k].affix_side == side],
                )
            )
            if desec:
                choices.append(((ANNUL, "Omen of Light"), []))
        available = []
        for names, rem in choices:
            cost = self.cost(names)
            if cost is not None:
                available.append(
                    (sum(k in self.targets for k in rem), cost * (1 + len(rem) / 2), rem, names)
                )
        if not available:
            return None
        _, spend, rem, names = min(available, key=lambda c: c[:2])
        # Random annulment order is a uniform permutation of the junk and old mods.
        # Stop on removing the junk. Every earlier old mod must be rebuilt.
        survivors = {}
        for n in range(len(rem) + 1):
            prob = 1 / ((len(rem) + 1) * math.comb(len(rem), n))
            for gone in combinations(rem, n):
                survivors[tuple(k for k in ids if k not in gone)] = prob
        self.cleanups[key] = (spend, survivors, names)
        return self.cleanups[key]

    def score(self, a, protect):
        if a.progress:
            # Selection heuristic only. Ranking uses whole-policy absorption cost.
            return 0, (a.loss if protect else 0), a.cost / a.progress
        if a.frees:
            return 1, a.loss, a.cost / a.frees
        return 2, 0, a.cost

    def chaos_repair(self, ids):
        # With one undesired removable modifier, every Chaos miss leaves the
        # identical roll pool for the next Chaos, even if the affix side changes.
        if ids in self.chaos_repairs:
            return self.chaos_repairs[ids]
        best = None
        if all(self.mods[k].fractured for k in ids):
            for name in ("Chaos Orb", "Greater Chaos Orb", "Perfect Chaos Orb"):
                cost = self.cost((name,))
                lever = self.pool.resolve_lever(name)
                if (
                    cost is None
                    or lever.max_item_level
                    and self.initial.ilvl > lever.max_item_level
                ):
                    continue
                rolls = self.rolls_for(RARE, ids, lever.min_mod_level_floor or 1, None)
                hits = {tuple(sorted((*ids, mid))): p for (mid, _, _), p in rolls.items() if mid}
                hit = sum(hits.values())
                if hit and (best is None or cost / hit < best[0]):
                    best = (cost / hit, {k: p / hit for k, p in hits.items()}, (name,), hit)
        self.chaos_repairs[ids] = best
        return best

    def transitions(self, action, directed, chaos, sample=False, *, usage=None):
        """Expected cost, consumable usage and outcomes of a click and its recovery."""
        total = action.cost
        done = 0.0
        edges = defaultdict(float)
        branches = []
        clean_names = set()
        if usage is not None:
            usage.update(action.names)
        for (ids, side, desec), p in action.outcomes.items():
            if self.count(ids) == len(self.specs):
                done += p
                if sample:
                    branches.append((p, None, action.cost))
                continue
            repeat = None
            if side is None:
                survivors = {ids: 1.0}
            else:
                repeat = self.chaos_repair(ids) if chaos and action.rarity == RARE else None
                repair = repeat[:3] if repeat else self.cleanup(ids, side, desec, directed)
                if repair is None:
                    return None
                cost, survivors, names = repair
                clean_names.add(names)
                total += p * cost
            for kept, q in survivors.items():
                if usage is not None and side is not None:
                    repeats = 1 / repeat[3] if repeat else 1 + len(ids) - len(kept)
                    for name in names:
                        usage[name] += p * q * repeats
                dest = action.rarity, kept
                terminal = self.count(kept) == len(self.specs)
                if terminal:
                    done += p * q
                else:
                    edges[dest] += p * q
                if sample:
                    spent = action.cost
                    if repeat:
                        spent = (spent, self.cost(names), repeat[3])
                    elif side:
                        spent += (1 + len(ids) - len(kept)) * self.cost(names)
                    branches.append((p * q, None if terminal else dest, spent))
        return total, done, edges, clean_names, branches

    def evaluate(self, protect, directed, first=None, chaos=False, overrides=None, *, sample=False):
        queue = deque([self.start])
        indices = {self.start: 0}
        rows = []
        decisions = {}
        recovery_rules = {}
        samples = []
        clean_names = set()
        while queue:
            key = queue.popleft()
            choices = self.candidates(key)
            if not choices or len(indices) > 500:
                return None
            action = (
                first
                if key == self.start and first is not None
                else min(choices, key=lambda a: self.score(a, protect))
            )
            action, d, c = (overrides or {}).get(key, (action, directed, chaos))
            decisions[key] = action
            transition = self.transitions(action, d, c, sample)
            if transition is None:
                return None
            total, done, edges, names, branches = transition
            clean_names.update(names)
            recovery_rules[key] = (d, c, tuple(sorted(names)))
            for dest in edges:
                if dest not in indices:
                    indices[dest] = len(indices)
                    queue.append(dest)
            rows.append((total, done, {indices[k]: p for k, p in edges.items()}))
            if sample:
                samples.append([(p, indices[k] if k else -1, cost) for p, k, cost in branches])
        if sample:
            self.quantiles = budget_percentiles(samples, self.rate)
            return
        values = absorption_values(rows)
        if values is None:
            return None
        self.values = dict(zip(indices, values, strict=True))
        expected = values[0]
        # Show a shortest positive-probability sequence to completion; the full
        # calculation above also follows all of the losing and recovery branches.
        steps = self.witness(decisions) or self.witness(decisions, recovery_rules)
        signature = (
            tuple(sorted((k, a.names) for k, a in decisions.items())),
            tuple(sorted((key, rule[2]) for key, rule in recovery_rules.items())),
            round(expected / self.rate, 10),
        )
        policy = []
        for key, action in decisions.items():
            d, c, names = recovery_rules[key]
            policy.append(
                {
                    "rarity": key[0].value,
                    "retained_ids": list(key[1]),
                    "currencies": list(action.names),
                    "recovery": [list(n) for n in names],
                    "prefer_side_annul": d,
                    "use_isolated_chaos": c,
                }
            )
        first_miss = None
        first_action = decisions[self.start]
        directed_first, chaos_first, _ = recovery_rules[self.start]
        for (ids, side, desec), _ in sorted(first_action.outcomes.items(), key=lambda o: -o[1]):
            if side is None or self.count(ids) == len(self.specs):
                continue
            chaos_result = (
                self.chaos_repair(ids) if chaos_first and first_action.rarity == RARE else None
            )
            if chaos_result:
                first_miss = {
                    "side": side.value,
                    "repeat_chaos": True,
                    "repair": list(chaos_result[2]),
                }
            else:
                cleanup = self.cleanup(ids, side, desec, directed_first)
                following = decisions.get((first_action.rarity, ids))
                first_miss = {
                    "side": side.value,
                    "repair": list(cleanup[2]),
                    "then": list(following.names) if following else [],
                }
            break
        return signature, {
            self.objective: expected / self.rate,
            "steps": steps,
            "recovery": [list(n) for n in sorted(clean_names)],
            "strategy": "按剩余总花费选择操作与补救"
            if overrides
            else ("优先保留已达标词缀" if protect else "优先单步成本效率")
            + (
                "，单一可移除词缀用混沌石重掷"
                if chaos
                else "，定向移除错词缀"
                if directed
                else "，普通无效石补救"
            ),
            "directed": directed,
            "states": len(rows),
            "policy": policy,
            "first_miss": first_miss,
        }

    def _witness_outcomes(self, action, recovery):
        for (ids, side, desec), p in sorted(action.outcomes.items(), key=lambda row: -row[1]):
            if side is None:
                yield ids, p, None
            elif recovery and p:
                directed, chaos, _ = recovery
                repeat = chaos and action.rarity == RARE and self.chaos_repair(ids)
                repair = repeat or self.cleanup(ids, side, desec, directed)
                if repair:
                    for kept, q in sorted(repair[1].items(), key=lambda row: -row[1]):
                        yield (
                            kept,
                            p * q,
                            {
                                "side": side.value,
                                "currencies": list(repair[2]),
                                "count": 1 if repeat else 1 + len(ids) - len(kept),
                                "chaos": bool(repeat),
                            },
                        )

    def witness(self, decisions, recovery_rules=None):
        todo = deque([(self.start, [])])
        seen = {self.start}
        while todo:
            key, path = todo.popleft()
            a = decisions[key]
            repair = recovery_rules[key] if recovery_rules else None
            for ids, p, cleanup in self._witness_outcomes(a, repair):
                if not p:
                    continue
                new = {self.targets[k] for k in ids if k in self.targets}
                old = {self.targets[k] for k in key[1] if k in self.targets}
                removed = next((self.mods[k].stat_text for k in key[1] if k not in ids), "")
                step = {
                    "before_ids": list(key[1]),
                    "after_ids": list(ids),
                    "before_rarity": key[0].value,
                    "currencies": list(a.names),
                    "sequential": len(a.names) > 1 and not a.names[1].startswith("Omen of "),
                    "chance": p,
                    "cost": a.cost,
                    "loss": a.loss,
                    "goal": "、".join(self.specs[i].label for i in sorted(new - old))
                    or "调整当前物品",
                    "removed": removed,
                    "example": "",
                }
                if cleanup:
                    step["cleanup"] = cleanup
                branch = [*path, step]
                if len(new) == len(self.specs):
                    return branch
                dest = a.rarity, ids
                if dest not in seen:
                    seen.add(dest)
                    todo.append((dest, branch))
        return []

    def describe_policy(self, route, options):
        from poe2brain.crafting.checkpoints import finish_options, step_details
        from poe2brain.crafting.workshop import mod_label

        rules = {(r["rarity"], tuple(r["retained_ids"])): r for r in route["policy"]}
        for step in route["steps"]:
            if "after_ids" not in step:
                continue
            before_ids = tuple(step.pop("before_ids"))
            after_ids = tuple(step.pop("after_ids"))
            rarity = ItemRarity(step.pop("before_rarity"))
            rule = rules[rarity.value, before_ids]
            click = next(
                a
                for a in self.candidates((rarity, before_ids))
                if list(a.names) == step["currencies"]
            )
            before = self.state(rarity, before_ids)
            after = self.state(click.rarity, after_ids)
            if removed := next((k for k in before_ids if k not in after_ids), None):
                step["removed"] = mod_label(options[removed])
            detail = step["guide"] = step_details(
                self.pool, before, after, step, self.specs, options
            )
            if step is route["steps"][-1]:
                detail["finish"] = finish_options(
                    self.pool, before, self.specs, (), options, self.prices
                )
            branches = []
            for (ids, side, desecrated), prob in click.outcomes.items():
                if prob <= 0:
                    continue
                if side is None:
                    if ids == after_ids or not (other := rules.get((click.rarity.value, ids))):
                        continue
                    hits = sorted(
                        {self.targets[k] for k in ids if k not in before_ids and k in self.targets}
                    )
                    if hits:
                        branches.append(
                            {
                                "hits": [self.specs[i].label for i in hits],
                                "next": other["currencies"],
                            }
                        )
                else:
                    if self.count(ids) == len(self.specs):
                        continue
                    chaos = (
                        rule["use_isolated_chaos"]
                        and click.rarity == RARE
                        and self.chaos_repair(ids)
                    )
                    repair = chaos or self.cleanup(ids, side, desecrated, rule["prefer_side_annul"])
                    if repair:
                        branches.append(
                            {
                                "side": side.value,
                                "repair": list(repair[2]),
                                "chaos": bool(chaos),
                                "lost": [
                                    self.specs[self.targets[k]].label
                                    for k in before_ids
                                    if k in self.targets and k not in ids
                                ],
                            }
                        )
            detail["branches"] = []
            for branch in branches:
                if branch not in detail["branches"]:
                    detail["branches"].append(branch)

    def ranked(self, *, quantiles=False):
        policies = {}
        first = sorted(self.candidates(self.start), key=lambda a: self.score(a, False))
        for protect, directed, opener, chaos in [
            (False, False, None, False),
            (True, True, None, False),
            (False, True, None, False),
            (False, True, None, True),
            *((False, False, a, False) for a in first[1:5]),
        ]:
            result = self.evaluate(protect, directed, opener, chaos)
            if result:
                signature, policy = result
                policies.setdefault(signature, (policy, (protect, directed, opener, chaos)))
        ranked = sorted(policies.values(), key=lambda pair: pair[0][self.objective])
        if ranked:
            original, params = ranked[0]
            overrides = {}
            best_improved = None
            self.evaluate(*params)
            for _ in range(4):
                changes = {}
                for key, current in self.values.items():
                    best = current
                    for action in self.candidates(key):
                        for d, c in ((False, False), (True, False), (True, True)):
                            t = self.transitions(action, d, c)
                            if t is None:
                                continue
                            cost, success, edges, _, _ = t
                            if not edges.keys() <= self.values.keys():
                                continue
                            exit_p = success + sum(p for k, p in edges.items() if k != key)
                            if exit_p <= 0:
                                continue
                            ev = (
                                cost + sum(p * self.values[k] for k, p in edges.items() if k != key)
                            ) / exit_p
                            if ev < best * (1 - 1e-10):
                                changes[key] = (action, d, c)
                                best = ev
                if not changes:
                    break
                overrides = {**overrides, **changes}
                result = self.evaluate(*params, overrides)
                if result is None:
                    break
                sig, improved = result
                if improved[self.objective] < original[self.objective] * (1 - 1e-10):
                    best_improved = sig, (improved, (*params, overrides))
                    original = improved
            if best_improved:
                sig, data = best_improved
                policies[sig] = data
            ranked = sorted(policies.values(), key=lambda pair: pair[0][self.objective])
        if quantiles and ranked:
            self.evaluate(*ranked[0][1], sample=True)
        return [p for p, _ in ranked]

    def material_plan(self, options):
        """Expected units of each consumable until completion on the same item."""
        routes = self.ranked()
        if not routes:
            return None
        best = routes[0]
        rules = best["policy"]
        keys = [(ItemRarity(r["rarity"]), tuple(r["retained_ids"])) for r in rules]
        indices = {key: i for i, key in enumerate(keys)}
        rows = []
        materials = set()
        for key, rule in zip(keys, rules, strict=True):
            action = next(a for a in self.candidates(key) if list(a.names) == rule["currencies"])
            usage = Counter()
            _, done, edges, _, _ = self.transitions(
                action, rule["prefer_side_annul"], rule["use_isolated_chaos"], usage=usage
            )
            rows.append((usage, done, {indices[k]: p for k, p in edges.items()}))
            materials.update(usage)
        units = {}
        for name in sorted(materials):
            values = absorption_values([(used[name], done, edges) for used, done, edges in rows])
            if values is None:
                return None
            if values[0] > 0:
                units[name] = values[0]
        self.describe_policy(best, options)
        return {"method": "same_item", "steps": best["steps"], "units": units}
