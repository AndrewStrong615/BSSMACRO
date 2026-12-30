-- Two snakes joined by a diagonal, over a square part of the field.
-- From Natro Macro's "XSnake" pattern (https://github.com/NatroTeam/NatroMacro, GPL-3.0).
SetName("XSnake")
SetLength(1)      -- Natro's size: 0.5 is small, 1 medium, 2 very large
SetWidth(1)       -- Natro's width: how many lanes or rounds

local size, reps = Pattern.Length, Pattern.Width
local tile = 4       -- studs in a flower

for round = 1, reps do
    Walk(Left, 4 * size * tile)
    Walk(Forward, 2 * size * tile)
    Walk(Right, 8 * size * tile)
    Walk(Forward, 2 * size * tile)
    Walk(Left, 8 * size * tile)
    Walk({Right, Backward}, 8 * size * math.sqrt(2) * tile)
    Walk(Left, 8 * size * tile)
    Walk(Forward, 2 * size * tile)
    Walk(Right, 8 * size * tile)
    Walk(Forward, 6.7 * size * tile)
    for i = 1, 2 do
        Walk(Left, 8 * size * tile)
        Walk(Backward, 2 * size * tile)
        Walk(Right, 8 * size * tile)
        Walk(Backward, (i + 1) * size * tile)
    end
    Walk(Left, 8 * size * tile)
    Walk({Forward, Right}, 4 * size * math.sqrt(2) * tile)
end
