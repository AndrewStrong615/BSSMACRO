-- A figure eight with a circle round it, one way and then the other.
-- From Natro Macro's "Auryn" pattern (https://github.com/NatroTeam/NatroMacro, GPL-3.0).
SetName("Auryn")
SetLength(1)      -- Natro's size: 0.5 is small, 1 medium, 2 very large
SetWidth(2)       -- Natro's width: how many lanes or rounds

local size, reps = Pattern.Length, Pattern.Width
local tile = 4       -- studs in a flower

for i = 1, reps do
    local step = 175 * 9 / 2000 * size * i * 1.1 * tile

    -- A corner cut off takes 1.4 times as long as a side.
    local function side(way, n) Walk(way, step * (n or 1)) end
    local function slant(a, b, n) Walk({a, b}, step * 1.4 * (n or 1)) end

    -- figure eight
    side(Forward) slant(Forward, Left) side(Left) slant(Left, Backward, 3)
    side(Left) slant(Left, Forward) side(Forward) slant(Forward, Right)
    side(Right) slant(Right, Backward, 3) side(Right) slant(Right, Forward)
    -- big circle, and half of one more to the other side
    side(Forward, 2) slant(Forward, Left, 2) side(Left, 2) slant(Left, Backward, 2)
    side(Backward, 2) slant(Backward, Right, 2) side(Right, 2) slant(Right, Forward, 2)
    side(Forward, 2) slant(Forward, Left, 2) side(Left, 2) slant(Left, Backward, 2)
    Sleep(50)
    -- figure eight, the other way round
    side(Backward) slant(Backward, Right) side(Right) slant(Right, Forward, 3)
    side(Right) slant(Right, Backward) side(Backward) slant(Backward, Left)
    side(Left) slant(Left, Forward) side(Left) slant(Left, Backward)
    side(Backward, 2) slant(Backward, Right, 2) side(Right, 2) slant(Right, Forward, 2)
    side(Forward, 2) slant(Forward, Left, 2) side(Left, 2) slant(Left, Backward, 2)
    side(Backward, 2) slant(Backward, Right, 2) side(Right, 2) slant(Right, Forward, 2)
end
