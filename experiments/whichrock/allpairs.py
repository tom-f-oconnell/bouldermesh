"""Every pair of climbs of each area compared as the server compares two (relevance.link_climbs()), not only 8 nearest."""
import collections, pickle, sys, time
from gmatch import E, match_many
part, of = int(sys.argv[1]), int(sys.argv[2]); by = collections.defaultdict(lambda: collections.defaultdict(list))
for i, e in enumerate(E): by[e["leaf"]][e["rock"]].append(i)
jobs = [(p, [x for b in s if b > a for x in s[b]]) for s in by.values() for a in s for p in s[a]]
jobs = [j for j in jobs if j[1]][part::of]
t = time.time(); m = match_many(jobs, batch=32, workers=8); pickle.dump(m, open(f"all-{part}.pkl", "wb")); print(len(m), "pairs", round(time.time() - t), "s")
