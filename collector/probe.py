import json
from github_api import Deferred


def fields(path="LICENSE", depth=1):
    p = json.dumps(path)
    file = "file(path:" + p + "){name oid type object{...on Blob{isTruncated text}}}"
    tree = "tree{entries{name type}}"
    return (
        "databaseId nameWithOwner isPrivate isFork isArchived stargazerCount owner{...on User{databaseId} ...on Organization{databaseId}} primaryLanguage{name} defaultBranchRef{name target{... on Commit{oid "
        + tree
        + " "
        + file
        + " history(first:"
        + str(depth)
        + ",path:"
        + p
        + "){nodes{oid committedDate parents(first:1){nodes{oid "
        + tree
        + " "
        + file
        + "}}}}}}}"
    )


def query(api, rows, path="LICENSE", depth=1):
    parts = []
    for i, r in enumerate(rows):
        owner, name = r["name"].split("/")
        parts.append(
            f"r{i}:repository(owner:{json.dumps(owner)},name:{json.dumps(name)}){{ ...Repo }}"
        )
    q = (
        "query{rateLimit{cost remaining} "
        + " ".join(parts)
        + "} fragment Repo on Repository{"
        + fields(path, depth)
        + "}"
    )
    result = api.request("graphql", query=q)
    if not result.get("data"):
        print(
            "GraphQL",
            str(
                [
                    (e.get("type"), e.get("message", "")[:100])
                    for e in result.get("errors", [])
                ]
            )[:300],
            flush=True,
        )
        raise Deferred("GraphQL could not return data")
    return result
