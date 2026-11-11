# Third-party skills

Skills written elsewhere that are used alongside this toolkit.
They are referenced, not vendored: nothing below is in this repository's tree.
Install them from their source at the pinned commit, and re-check the licence before vendoring any of them.

| Skill | Source | Pinned commit | Licence | Notes |
|---|---|---|---|---|
| `d3-viz` | [chrisvoncsefalvay/claude-d3js-skill](https://github.com/chrisvoncsefalvay/claude-d3js-skill) (repository root) | `e198c87d03f1c9811acbff681886fac24baee53d` (2025-10-18) | **none declared** — all rights reserved by default | Reference only; do not copy into this repository. Its frontmatter `name` is `d3-viz`: install it into a directory of that name, because the slash command comes from the directory name (one workspace installed it as `d3js-visualization/`, which `drift.sh` flags as a name mismatch) |
| `executing-nist-rmf-authorization-to-operate` | [mukul975/Anthropic-Cybersecurity-Skills](https://github.com/mukul975/Anthropic-Cybersecurity-Skills), `skills/executing-nist-rmf-authorization-to-operate/` | `e8832748d3122ae625457f2126cbb32b2e46fb65` (2026-06-04) | Apache-2.0 | Referenced. Vendoring is permitted with the LICENSE, a NOTICE naming the source repository and pinned commit, and a "modified" notice on any changed file |

Pinned commits were checked on 2026-11-10: the copies in use in the field were byte-identical to these commits.

## Installing at the pinned commit

```bash
# d3-viz
git clone https://github.com/chrisvoncsefalvay/claude-d3js-skill /tmp/d3-viz
git -C /tmp/d3-viz checkout e198c87d03f1c9811acbff681886fac24baee53d
mkdir -p <target>/.claude/skills/d3-viz
cp -R /tmp/d3-viz/SKILL.md /tmp/d3-viz/assets /tmp/d3-viz/references <target>/.claude/skills/d3-viz/

# executing-nist-rmf-authorization-to-operate
git clone https://github.com/mukul975/Anthropic-Cybersecurity-Skills /tmp/cyber-skills
git -C /tmp/cyber-skills checkout e8832748d3122ae625457f2126cbb32b2e46fb65
cp -R /tmp/cyber-skills/skills/executing-nist-rmf-authorization-to-operate <target>/.claude/skills/
```

Read a third-party skill before installing it: a skill's instructions and scripts run with the session's permissions.
