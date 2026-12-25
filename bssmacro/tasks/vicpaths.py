"""The walk that looks for the Vicious Bee from below the ground, and the ways to it.

Converted from Fuzzy Macro (https://github.com/Fuzzy-Team/Fuzzy-Macro, commit 905f9d1,
paths/vic, BSD 3-Clause, see NOTICE.md). One walk from the hive past five fields, with no
reset in between. At each it stops where the camera, low and zoomed out, is under the
ground: from there the bee shows where it hides, before it attacks.

A step is (what, how much): keys of "wasd" and tiles to walk, a camera key and how
often to press it, "jump" or "glide" and the seconds to wait after it, "sleep" and
seconds, "hold w" and seconds, "lock" (shift lock) and whether on, "drag" (the camera,
with the mouse) and (x, y), or "cannon": fire it, after a new try from the hive if we
aren't at it.
"""

TO_PEPPER = [       # begins at the ramp end of the hives
    ("jump", 0), ("d", 3), ("wd", 1.5), ("d", 25.29),
    ("jump", 0.303), ("d", 0.91), ("wd", 9.83),
    ("jump", 0.27), ("w", 16),
    ("jump", 0.219), ("w", 4.18), ("sleep", 0.1),
    ("jump", 0.235), ("w", 2.95), ("sleep", 0.1),
    ("jump", 0.237), ("w", 3), ("wd", 11), ("w", 3),
    ("jump", 0.267), ("w", 2.66), ("wd", 13),
    ("jump", 0.23), ("d", 10), ("sd", 5),
    ("lock", True), ("pagedown", 13), ("pageup", 5), ("o", 5),
]
TO_MOUNTAIN_TOP = [
    (".", 4), ("pageup", 2), ("jump", 0.3), ("hold a", 0.3), ("sleep", 0.3),
    (".", 1), ("glide", 3.01), (".", 1), ("sleep", 0.6), ("jump", 1.2),
    ("cannon", 1.8), ("glide now", 1.3), (",", 2), ("sleep", 0.44), ("jump", 0.7),
    ("a", 5.5), ("w", 9), (".", 4), ("w", 6),
    ("pageup", 13), ("pagedown", 5), ("d", 1.2), ("o", 7),
    ("lock", False), ("sleep", 0.05), ("drag", (0, -25)), ("sleep", 0.05),
    ("drag", (-40, 0)), ("sleep", 0.05), ("lock", True), ("o", 7),
]
TO_SPIDER = [
    ("o", 4), ("w", 9), ("glide", 2.8), (".", 1), ("sleep", 1.0), (".", 1), ("sleep", 0.3),
    ("jump", 1.5), ("w", 7), ("d", 16),
]
TO_CACTUS = [
    ("jump", 0.2), ("hold w", 0.5), (".", 1), ("w", 13), (",", 1),
    ("glide", 1.0), ("w", 9), (".", 1), ("glide", 1.0), ("w", 2), (".", 1), ("glide", 1.0),
    (",", 2), ("d", 6), ("w", 3), ("pagedown", 10), ("pageup", 2),
]
CACTUS_BACK = [("pagedown", 5)]
TO_ROSE = [
    (",", 1), ("pageup", 6), ("glide", 1.0), (",", 1), ("glide", 1.0), ("wd", 9), ("w", 1.5),
    ("jump", 0.3), ("hold w", 0.4), ("wd", 17), ("w", 2), ("sleep", 0.6), ("s", 10), ("sd", 1.5),
    ("pagedown", 10), ("pageup", 6), ("o", 7), ("sd", 1.5),
]

# Where to look, in this order: the field, how to get there, and what to do after the look.
LOOKS = [
    ("pepper", TO_PEPPER, []),
    ("mountain top", TO_MOUNTAIN_TOP, [(".", 1)]),
    ("spider", TO_SPIDER, []),
    ("cactus", TO_CACTUS, []),
    ("cactus", CACTUS_BACK, []),
    ("rose", TO_ROSE, []),
]

# From where we saw it: round the field until it comes out, then to where we fight it.
APPROACH = {
    "pepper": [
        ("jump", 0.3), ("d", 7), ("glide", 1.0), ("w", 7), ("d", 6),
        (".", 4), ("glide", 1.0), ("w", 8), ("a", 6),
        (".", 4), ("glide", 1.0), ("w", 9), ("lock", False), ("sa", 7), ("s", 6),
    ],
    "mountain top": [
        ("jump", 0.25), ("sd", 8), ("glide", 1.0), ("w", 7), ("d", 5.5),
        (".", 4), ("glide", 1.0), ("w", 9), ("a", 5.5),
        (".", 4), ("glide", 1.0), ("w", 9), ("d", 5.5),
        (".", 4), ("glide", 1.0), ("w", 5), ("lock", False), ("sd", 8), ("d", 2),
    ],
    "spider": [
        ("jump", 0.2), ("hold w", 0.5), (".", 1), ("w", 6), (".", 1), ("w", 8),
        ("glide", 1.0), ("w", 6), ("a", 5),
        (".", 4), ("glide", 1.0), ("w", 8), ("d", 5),
        (".", 4), ("glide", 1.0), ("w", 8), ("a", 5),
        (".", 4), ("glide", 1.0), ("w", 8), ("lock", False), ("sa", 15),
    ],
    "cactus": [
        ("pageup", 9), (",", 1), ("glide", 1.0), (",", 1), ("glide", 1.0), (".", 1), ("w", 10),
        ("jump", 0.3), ("w", 3.5), (".", 3), ("w", 41.5), (".", 2),
        ("glide", 1.0), ("glide", 1.0), ("a", 6.5),
        (".", 4), ("glide", 1.0), ("glide", 1.0), ("lock", False), ("s", 10),
    ],
    "rose": [
        ("w", 24), (".", 2), ("jump", 0.34), ("w", 4), ("wd", 6.5),
        ("glide", 1.0), ("w", 7), ("d", 6),
        (".", 4), ("glide", 1.0), ("w", 10), ("a", 6),
        (".", 4), ("glide", 1.0), ("w", 10), ("lock", False), ("s", 8), ("sa", 8),
    ],
}
