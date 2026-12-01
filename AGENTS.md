## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, use the installed Graphify skill or instructions before doing anything else.

- For codebase questions, query Graphify before searching source. Use the active worktree's graph when available, then the primary checkout's graph from the same Git repository. Run this from anywhere in the worktree, substituting the actual question.

  ```sh
  export GRAPHIFY_NO_AUTO_REFRESH=1
  graph="$(git rev-parse --show-toplevel)/graphify-out/graph.json"
  if [ ! -r "$graph" ]; then
    primary=$(git worktree list --porcelain | sed -n '1s/^worktree //p')
    graph="$primary/graphify-out/graph.json"
  fi
  if [ -r "$graph" ] && command -v graphify >/dev/null 2>&1; then
    graphify query "<question>" --graph "$graph"
  fi
  ```

- Pass the selected path with `--graph` to `graphify path`, `explain`, and `section` as well. Verify findings against files in the active worktree, especially branch changes. If neither checkout has a readable graph or the CLI is unavailable, use source search.
- Include this lookup rule in code-exploration tasks delegated to other agents. Use `GRAPHIFY_NO_AUTO_REFRESH=1` for Graphify commands so lookups preserve installed agent skills.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Use source directly when investigating incorrect graph output or when the user asks to skip Graphify.
- Use the selected graph’s directory (`dirname "$graph"`) to locate its optional `wiki/index.md` for broad navigation. Read its `GRAPH_REPORT.md` for architecture reviews or when a focused query needs more context.
- After modifying code, run `graphify update .` from the active worktree root when it owns a local graph (AST-only, no API cost). Use the primary graph as a read-only reference from linked worktrees. When a task needs a branch-specific graph of changed skills or documentation, run the full Graphify skill in that worktree with its own output directory.
