# Made-up buildings and a mission for the manual's pictures (manuals/img). Writes, in the current folder:
#   city.geojson     made-up buildings, about 26,000
#   example.mission  five waypoints over them
# The city lies in the middle of the Atlantic (35 N, 40 W): the pictures show the drone's coordinates, and nobody's real
# place may be in them. Never take a picture for the manual with a real mission, flight or area.
# Then import the buildings into a separate data folder, so nothing lands in the repository:
#   mkdir -p /tmp/pics && cd /tmp/pics && python3 ~/uavmap/test/manual_pictures/make_city.py
#   UAVMAP_DATA=/tmp/pics/data ~/uavmap/.venv/bin/python ~/uavmap/lib/build_city.py city.geojson --source "Example city (made-up buildings)"
# and take the pictures with pics.js (how: at its top).
import json, random, math
random.seed(7); feats=[]; lat0, lon0, n = 34.955, -40.000, 170
for i in range(n):
    for j in range(n):
        if random.random() < .06 or (i // 14 + j // 11) % 23 == 5: continue
        x, y = lon0 + i * .00045 + (i // 6) * .00012, lat0 + j * .00036 + (j // 5) * .0001
        w, h, a = random.uniform(.00016, .00036), random.uniform(.00012, .0003), .35
        c, s = math.cos(a), math.sin(a); px0, py0 = x - lon0, y - lat0
        ring = [[round(lon0 + (px0 + px * w) * c - (py0 + py * h) * s + .004, 7), round(lat0 + (px0 + px * w) * s * .82 + (py0 + py * h) * c - .006, 7)] for px, py in ((0,0),(1,0),(1,1),(0,1),(0,0))]
        H = random.choice((4, 5, 6, 8, 9, 12)) if random.random() < .9 else random.choice((24, 33, 45, 58, 75))
        feats.append('{"type":"Feature","properties":{"height":%d},"geometry":{"type":"Polygon","coordinates":[%s]}}' % (H, json.dumps(ring)))
open('city.geojson', 'w').write('{"type":"FeatureCollection","features":[\n' + ',\n'.join(feats) + '\n]}')
pts = [(34.9805, -39.9760), (34.9925, -39.9680), (34.9940, -39.9540), (34.9845, -39.9480), (34.9785, -39.9590)]
items = ''.join(f'<missionitem no="{k}" action="WAYPOINT" lat="{a}" lon="{o}" alt="{alt}" parameter1="0" parameter2="0" parameter3="0" flag="{165 if k == 5 else 0}"/>' for k, ((a, o), alt) in enumerate(zip(pts, (60, 60, 48, 42, 55)), 1))
open('example.mission', 'w').write(f'<?xml version="1.0"?><mission><version value="2.3-pre8"/>{items}</mission>')
