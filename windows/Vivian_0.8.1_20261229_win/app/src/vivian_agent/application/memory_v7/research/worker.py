"""Closed synthetic kernel. The query is the origin."""
def nearest(leaves, count):
    ordered = sorted(range(len(leaves)), key=lambda i: abs(sum(leaves[i])/len(leaves[i])))
    return min((abs(x), i, j) for i in ordered[:count] for j, x in enumerate(leaves[i]))[1:]


if __name__ == "__main__":
    import json
    import sys
    leaves, count = json.loads(sys.stdin.read(512))
    if count not in (1, 2) or not 1 <= len(leaves) <= 3 or any(len(v) != 2 for v in leaves):
        raise ValueError("OUT_OF_BOUNDS")
    print(json.dumps(nearest(leaves, count)))
