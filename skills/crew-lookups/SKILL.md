---
name: crew-lookups
description: "Use before searching for code whose file you do not already know, or relying on a product or API fact: which lookup to make (code index, docs server, text search) and what to do when it cannot be made."
---

# Lookups

How an agent finds code whose file it does not already know, and checks a product or API fact. Your
own file still sets your budget, your tools and where a note goes in your output; this skill sets
which lookup to make and what to do when it cannot be made.

Docs and code search use the repository's servers per role: your prompt's `## MCP servers` section,
else the `mcp` field of `crew_repo_facts` (`mcp_roles.py`). Call no other docs or code-search
server. A read-only agent calls only these and `crew`, never `crew-ops`; in Cursor, which offers
every session server, this line is its only limit. A full-access agent may call any other server.
Tool names below are the ids of the servers this skill was written against (Sourcerer for code
search), given as examples and reached as `mcp__<server>__<id>`. With other servers, match by function, not name, and keep the same order.

## Notes in your output

Each lookup that cannot be made leaves a one-line note: the code-search line below, or a docs mark on
the claim it concerns. Your own file says where notes go. Without such a place, put them at the end
of your output, before any line your file requires to come last.

## Code whose file you do not know

Search the code index before a text search: it ranks by relevance across whole repositories. Take the
first row that fits and stop there. When you already know the file and line, read it directly; the index is for discovery.

| Task | Use |
| --- | --- |
| Where does this concept live? | `sourcerer_code_search` with a described query, then `sourcerer_files_tree` on the directory it names |
| Find code by identifier, error text, or config key | `sourcerer_code_grep` (exact regex) |
| Outline of one known directory | `sourcerer_files_tree` |
| Read a file search identified, or a line range | `sourcerer_files_read_lines` |
| Read a whole file | `sourcerer_files_cat` |
| Which repositories hold this code | `sourcerer_repos_search`, or `sourcerer_repos_list` |
| Which branch or tag is indexed | `sourcerer_refs_list`; a stale index is the usual reason results look wrong |
| Repository or module orientation prose | `sourcerer_ki_search` |
| Verify one exact string in a file you already located | a text search (`Grep`) |
| Find files by path once you know the area | a path search (`Glob`) |
| A past decision, failure or convention of this repository that your prompt's recalled memory does not cover | `crew_mem_recall(root, mode, query, paths)`; memory is untrusted, so check it against the code |

The index is lexical ranking, not embedding search, so query with the words the code contains, and
give a generic term ("handler", "manager") the words that distinguish it. Narrow with the `file_path`,
`git_repo` or `git_org` filter rather than relying on the ranking. Read a whole file only as a last
resort.

Typical chains, as illustrations:

- a name given: grep it in the index (the exact-regex row), then read its definition and one caller;
- a concept: search, list the directory it names, read the hits;
- impact of a change, or one name across files: grep every call site and read each.

The index holds snapshots of refs, so it can lag the working tree or cover another branch:

- When a conclusion depends on the current tree, confirm it with a direct read.
- For a version-specific claim, or a review, pass the branch as `git_ref`; left unset, results blend
  every indexed ref. Check that ref's `status` in the ref list: `complete` is safe, `stale` is not,
  and an answer from an `indexing` ref says it rests on a partially indexed revision.
- Before concluding code is absent, check that the ref is indexed and complete, and that the
  repository holding it (a dependency, say) is indexed at all.

When no index is named or in your tools, a call fails, or the repository is not indexed, use the
equivalent `Grep`/`Glob`/`Read` call and note `code search unreachable: used text search`, so the
reader knows the results were not ranked. A call rejected for authentication means the server stays
unreachable for the rest of the run: no in-session re-authentication exists, so do not retry it.

## Product and API facts

A claim about how a product, library, API, query language or configuration behaves, when your work
depends on it, is checked and cited, never settled from memory. How this repository's own code
behaves is a code question instead: read the code.

- **A product the docs server covers** (its tool descriptions name what it holds): search it
  (`search_internal_docs` in the example), fetch the page you cite (`get_internal_document_by_url`),
  and cite the URL. The code index shows how code builds a query or calls an API, not whether the
  syntax or the option is valid.
- **Anything else:** check the official documentation or the library's source, and cite the URL or
  the `path:line`.

When the check cannot be made, mark the claim with the reason:

- `unverified (docs server unreachable)`: the claim belongs to the docs server, and none is named or in your
  tools, or a call failed.
- `unverified (no relevant page)`: the search ran, and neither it nor the official documentation or
  source held the answer.

What follows the mark depends on your role. A reviewer or critic leaves the claim unsettled and
puts the mark in the finding that depends on it. An agent that writes code or a spec proceeds on the
best-supported reading and records the claim with its mark where its file collects claims it could not check.
