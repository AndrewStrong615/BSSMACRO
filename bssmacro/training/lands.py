"""What lies round each field: the neighbouring fields, drops, walls and plants.

Traced from pictures of the live game (Dec 21-22, 2026), as the overview
camera sees each field after its route: x is studs right of the field's
middle, z studs up from it, and a level is studs above the field. Cactus,
stump, blue flower, bamboo, mushroom, clover, dandelion and rose were stitched
together from whole films, sunflower, pine tree, pumpkin, mountain top and coconut come
from single pictures from above, and the others from pictures taken at a slant,
so their distances are rougher. Which way strawberry and pepper lie comes from
how far the live walks went each way.
"""

from __future__ import annotations

from dataclasses import dataclass, field

Colour = tuple[int, int, int]

GRASS, LAWN, HILL = (80, 140, 55), (66, 160, 80), (48, 105, 25)
YELLOW, OCHRE, BLUE = (255, 225, 55), (190, 145, 35), (32, 75, 190)
GREY, SLATE, ROCK = (150, 150, 150), (75, 75, 85), (112, 110, 100)
SAND, EARTH, WOOD = (212, 175, 120), (105, 65, 48), (125, 88, 75)
SKY, PINE, WHITE, RED = (55, 105, 155), (28, 72, 48), (245, 245, 245), (225, 40, 40)
ORANGE, LEAF, NIGHT_BLUE = (240, 145, 30), (40, 170, 50), (15, 20, 200)

DROP = -20.0        # down to the part of the map below
VOID = -60.0        # past the end of the map


@dataclass(frozen=True)
class Bed:
    """Flowers: how common each colour and each size (1-3 flowers a tile) is."""

    white: float = 0.0
    red: float = 0.0
    blue: float = 0.0
    sizes: tuple[float, float, float] = (1.0, 0.0, 0.0)


@dataclass(frozen=True)
class Patch:
    """A piece of ground: from (x0, z0) to (x1, z1), or a circle in it."""

    x0: float
    z0: float
    x1: float
    z1: float
    what: Colour | Bed
    level: float = 0.0
    round: bool = False


@dataclass(frozen=True)
class Thing:
    """Something that stands up: a wall, a rock, a tree's crown. It reaches
    from ``bottom`` to ``top`` studs above the field, so a crown can be walked
    under, and hides what's behind and below it."""

    x0: float
    z0: float
    x1: float
    z1: float
    colour: Colour
    top: float
    bottom: float = -30.0
    round: bool = False
    turn: float = 0.0       # degrees


@dataclass(frozen=True)
class Land:
    size: tuple[int, int]           # flowers across and up, the way the camera sees it
    bed: Bed
    ground: Colour = GRASS          # what's round it where no patch lies
    level: float = -1.0             # and how much lower: a field is a low block
    patches: tuple[Patch, ...] = ()
    things: tuple[Thing, ...] = ()
    start: tuple[float, float] = (0.0, 0.0)         # where the route arrives
    disc: bool = False              # a round field (stump)
    solid: tuple[Thing, ...] = field(default=())    # stands in the field itself


SINGLE, FEW, DOUBLE, TRIPLE = (1.0, 0.0, 0.0), (0.7, 0.3, 0.0), (0.1, 0.9, 0.0), (0.0, 0.25, 0.75)
SUNFLOWER = Bed(.70, .15, .15, FEW)
DANDELION = Bed(.86, .06, .08, FEW)
MUSHROOM = Bed(.35, .65, 0, FEW)
BLUE_FLOWER = Bed(.42, 0, .58, FEW)
CLOVER = Bed(.36, .32, .32, (.35, .65, 0))
STRAWBERRY = Bed(.32, .68, 0, (.75, .25, 0))
SPIDER = Bed(1, 0, 0, DOUBLE)
BAMBOO = Bed(.25, 0, .75, (.1, .9, 0))
PINEAPPLE = Bed(.90, .05, .05, DOUBLE)
STUMP = Bed(.18, .06, .76, TRIPLE)
CACTUS = Bed(.14, .46, .40, (0, .45, .55))
PUMPKIN = Bed(.58, .24, .18, (0, .25, .75))
PINE_TREE = Bed(.22, 0, .78, (0, .6, .4))
ROSE = Bed(.27, .73, 0, DOUBLE)
MOUNTAIN_TOP = Bed(0, .48, .52, TRIPLE)
COCONUT = Bed(.92, .05, .03, TRIPLE)
PEPPER = Bed(.18, .82, 0, (0, .4, .6))


def _plant(x: float, z: float, r: float, colour: Colour, top: float, bottom: float = 8.0) -> Thing:
    return Thing(x - r, z - r, x + r, z + r, colour, top, bottom, round=True)


def _rock(x: float, z: float, r: float, colour: Colour, top: float) -> Thing:
    return Thing(x - r, z - r, x + r, z + r, colour, top, round=True)


LANDS: dict[str, Land] = {
    "sunflower": Land(
        (33, 20), SUNFLOWER, LAWN,
        patches=(Patch(103, -110, 195, 25, MUSHROOM, 1.0),
                 *(Patch(74, z, 87, z + 7, WOOD, -0.8) for z in range(-90, 40, 22))),
        things=(Thing(-90, 44, 160, 80, YELLOW, 22), Thing(-105, 28, -76, 60, SLATE, 24),
                _plant(-75, 14, 8, YELLOW, 14, 9), _plant(30, 45, 9, YELLOW, 18, 12),
                _plant(58, 38, 8, YELLOW, 18, 12), Thing(-100, -45, -78, -42, WHITE, 5)),
        start=(-10, 12)),
    "dandelion": Land(
        (18, 36), DANDELION, LAWN,
        patches=(Patch(-97, 8, -57, 52, YELLOW, 0.0), Patch(-120, -90, -65, 5, MUSHROOM, 1.0),
                 *(Patch(-54, z, -42, z + 6, WOOD, -0.8) for z in (-27, -15, 2, 27, 43)),
                 *(Patch(58, z, 80, z + 10, SLATE, -0.8) for z in (0, 20, 36, 50, 64))),
        things=(Thing(36, 15, 40, 100, WHITE, 6), Thing(43, 12, 62, 32, YELLOW, 8),
                Thing(-120, 92, 90, 130, HILL, 20),
                _plant(28, 45, 6, WHITE, 20, 14), _plant(28, 12, 5, WHITE, 20, 14),
                _plant(-38, -20, 6, WHITE, 20, 14)),
        start=(14, 1)),
    "mushroom": Land(
        (32, 23), MUSHROOM, LAWN,
        patches=(Patch(-60, -200, 72, -78, SUNFLOWER, 1.0),
                 *(Patch(x, -64, x + 7, -51, WOOD, -0.8) for x in range(-60, 60, 18)),
                 Patch(64, -50, 67, 46, OCHRE, -1.0)),
        things=(Thing(67, -55, 110, 60, YELLOW, 22), Thing(-125, -60, -70, 30, RED, 26),
                _plant(-52, -30, 18, RED, 24, 11), _plant(-32, 32, 13, RED, 20, 10),
                _plant(16, 34, 18, RED, 26, 12), _plant(50, 30, 20, RED, 26, 12),
                _rock(66, -24, 4, RED, 5), Thing(-70, 48, 80, 90, HILL, 20)),
        start=(-6, 0)),
    "blue flower": Land(
        (17, 43), BLUE_FLOWER, LAWN,
        patches=(Patch(64, -45, 180, 60, CLOVER, 20.0),
                 Patch(38, -90, 78, -38, WOOD, -0.5)),
        things=(Thing(-120, -110, -36, 140, YELLOW, 24), Thing(-140, 60, -45, 130, BLUE, 34),
                Thing(36, -38, 64, 100, HILL, 20), _plant(40, 74, 16, NIGHT_BLUE, 16, 10),
                _plant(-32, -16, 7, NIGHT_BLUE, 10, 6), _plant(-30, -36, 7, NIGHT_BLUE, 10, 6),
                _plant(28, -55, 6, NIGHT_BLUE, 9, 5), Thing(-40, 104, 60, 130, BLUE, 24)),
        start=(-22, 32)),
    "clover": Land(
        (26, 29), CLOVER, GRASS,
        patches=(Patch(-110, -140, -88, 100, HILL, DROP), Patch(-160, -160, -92, 60, BLUE_FLOWER, DROP),
                 # Right under its lower edge, with only the ledge's side between (film, Dec 22).
                 Patch(-60, -120, 75, -59, BLUE_FLOWER, DROP)),
        things=(_plant(10, 34, 13, LEAF, 14, 8), _plant(-51, -5, 11, LEAF, 10, 5),
                Thing(30, 48, 75, 75, PINE, 18), Thing(70, -60, 100, 40, YELLOW, 22),
                _plant(40, 36, 6, WOOD, 16, 12)),
        start=(-22, -2)),
    "strawberry": Land(
        (26, 22), STRAWBERRY, YELLOW, -3.0,
        patches=(Patch(-200, -52, -88, 38, SPIDER, 0.0),),
        things=(Thing(-140, 48, 95, 90, BLUE, 34), Thing(56, -60, 95, 90, HILL, 34),
                _rock(42, 38, 11, RED, 18), _rock(47, -38, 10, RED, 18),
                _plant(54, -12, 10, LEAF, 12, 7)),
        start=(22, -3)),
    "spider": Land(
        (28, 26), SPIDER, YELLOW, -3.0,
        patches=(Patch(-190, -50, -96, 54, STRAWBERRY, 0.0),),
        things=(Thing(-120, 58, 130, 90, HILL, 34), Thing(-26, 54, 28, 60, SLATE, 26),
                _rock(-68, 44, 11, SLATE, 6), Thing(-60, -110, 130, -90, BLUE, 26),
                _plant(-34, 54, 10, WHITE, 20, 6), _plant(38, 54, 10, WHITE, 20, 6),
                _rock(-76, -40, 9, RED, 12)),
        start=(0, 0)),
    "bamboo": Land(
        (18, 39), BAMBOO, YELLOW,
        things=(Thing(-150, -90, -39, 120, HILL, 30), Thing(-60, 82, 90, 120, BLUE, 34),
                Thing(16, 72, 90, 84, BLUE, 34), Thing(60, 5, 110, 40, EARTH, 12),
                _plant(-34, -20, 8, LEAF, 22, 7), _plant(-30, 74, 7, LEAF, 22, 7),
                _rock(74, -58, 9, WHITE, 1)),
        start=(-26, 58)),
    "pineapple": Land(
        (33, 23), PINEAPPLE, GRASS,
        patches=(Patch(-150, 52, 150, 130, SKY, VOID), Patch(-120, -110, 130, -80, HILL, DROP)),
        things=(_rock(78, 34, 26, OCHRE, 34), _rock(-76, -30, 14, OCHRE, 22),
                Thing(-130, -80, -100, 60, HILL, 20), Thing(95, -80, 130, 10, EARTH, 24)),
        start=(10, 0)),
    "stump": Land(
        (27, 27), STUMP, EARTH, DROP, disc=True,
        patches=(Patch(-88, -84, 88, 84, EARTH, -12.0, round=True),
                 # The bark round it is as high: rings lie flat on it (live, Dec 22).
                 Patch(-67, -64, 67, 64, EARTH, -1.0, round=True),
                 Patch(-61, -58, 61, 58, SAND, -1.0, round=True),
                 Patch(78, -60, 160, 120, SKY, VOID), Patch(-100, -50, -64, 60, GRASS, -14.0)),
        things=(Thing(-26, 58, -10, 90, SLATE, 26), Thing(14, 58, 34, 90, SLATE, 26),
                Thing(-130, -70, -96, 70, GREY, 10), _rock(-55, -110, 25, OCHRE, 6)),
        start=(-14, 34)),
    "cactus": Land(
        (33, 18), CACTUS, GRASS,
        patches=(Patch(-140, 39, 20, 140, STRAWBERRY, DROP), Patch(-66, -116, 66, -48, PUMPKIN, 0.0),
                 Patch(93, -130, 190, -24, PINE_TREE, 0.0), Patch(-140, 39, -72, 140, GREY, DROP)),
        things=(Thing(-140, -30, -68, 38, GREY, 14), _rock(-78, -44, 21, ROCK, 15),
                Thing(20, 38, 75, 100, BLUE, 16), Thing(75, 44, 140, 80, BLUE, 16),
                Thing(-22, 40, 4, 43, WHITE, 5, -20), _rock(60, -47, 7, ORANGE, 8),
                Thing(-60, 36, -52, 44, LEAF, 16, -1), Thing(6, 36, 13, 44, LEAF, 18, -1),
                Thing(-68, -6, -62, 2, LEAF, 18, -1), Thing(66, -12, 72, -4, LEAF, 10, -1)),
        start=(-4, -40)),
    "pumpkin": Land(
        (33, 17), PUMPKIN, GRASS,
        patches=(Patch(-66, -118, 66, -46, CACTUS, 0.0), Patch(-185, -62, -93, 62, PINE_TREE, 0.0)),
        things=(Thing(-52, 37, 130, 70, GREY, 34), Thing(69, -20, 130, 40, GREY, 34),
                _rock(80, -38, 19, ROCK, 18), _rock(-62, 32, 7, ORANGE, 8),
                _rock(-62, -36, 7, ORANGE, 8), _rock(60, 34, 9, ORANGE, 11),
                _plant(-92, 40, 14, PINE, 34, 9)),
        start=(-15, -10)),
    "pine tree": Land(
        (23, 31), PINE_TREE, GRASS,
        patches=(Patch(-150, 66, 160, 140, SKY, VOID), Patch(73, -50, 205, 18, PUMPKIN, 0.0),
                 Patch(73, -140, 205, -62, CACTUS, 0.0)),
        things=(_plant(-52, 22, 27, PINE, 38, 10), _plant(-60, -16, 17, PINE, 30, 10),
                _plant(38, 66, 16, PINE, 36, 9), _rock(76, 14, 7, ORANGE, 8),
                Thing(90, 20, 180, 66, GREY, 30), Thing(-120, -80, -66, 70, SLATE, 20),
                _plant(30, -66, 14, PINE, 32, 10)),
        start=(0, 40)),
    "rose": Land(
        (20, 31), ROSE, YELLOW,
        patches=(Patch(-90, -140, 20, -78, SUNFLOWER, 1.0),),
        things=(Thing(-110, -50, -46, 90, RED, 20), Thing(-26, -76, 90, -66, SLATE, 12),
                Thing(43, -140, 110, -10, SLATE, 30), Thing(55, -10, 110, 60, HILL, 18),
                _plant(-32, 38, 13, RED, 16, 9), _plant(-8, 48, 9, RED, 16, 9),
                _plant(-34, -54, 7, RED, 16, 9), _plant(32, -52, 8, RED, 16, 9)),
        start=(10, 8)),
    "mountain top": Land(
        (24, 28), MOUNTAIN_TOP, SLATE,
        patches=(Patch(-140, 0, -50, 120, GREY, DROP), Patch(-120, -110, -62, 0, GREY, -3.0),
                 Patch(-75, -100, -53, -70, WHITE, -1.0)),
        things=(Thing(51, -90, 100, 90, SLATE, 30), Thing(-18, 60, 22, 90, BLUE, 26),
                Thing(22, 62, 60, 80, SLATE, 9)),
        start=(4, 12)),
    "pepper": Land(
        (27, 21), PEPPER, HILL,
        patches=(Patch(-180, 50, 90, 120, SKY, VOID), Patch(-180, -47, -80, 70, SKY, VOID),
                 Patch(-120, -120, 50, -66, HILL, DROP), Patch(50, -120, 150, -55, GREY, -4.0)),
        things=(Thing(75, -31, 140, 55, HILL, 20), Thing(-64, 8, -52, 38, RED, 20, 3, turn=-20),
                _plant(-49, 41, 9, YELLOW, 14, 4), Thing(13, 44, 49, 52, RED, 8, 0),
                _rock(62, -34, 6, RED, 15), _plant(-64, -33, 9, YELLOW, 10, 3)),
        start=(5, 5)),
    "coconut": Land(
        (30, 21), COCONUT, GRASS,
        patches=(Patch(-150, 48, 150, 130, SKY, VOID), Patch(-150, -80, -66, 60, SKY, VOID),
                 Patch(-70, -120, 100, -56, HILL, DROP)),
        things=(Thing(70, -56, 120, 60, HILL, 16), _rock(56, 6, 13, EARTH, 16),
                _plant(60, 32, 24, LEAF, 34, 14), _plant(-66, 20, 22, LEAF, 34, 14),
                _rock(-55, -20, 9, EARTH, 12)),
        start=(-4, -4)),
}


def half_size(name: str) -> tuple[float, float]:
    """Half the field's width and depth in studs, the way the camera sees it."""
    w, d = LANDS[name].size
    return w * 2.0, d * 2.0
