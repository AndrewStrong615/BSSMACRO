-- An X of two snakes, with a trip into the far corner. Best in the corner of a field.
-- From Natro Macro's "CornerXSnake" pattern (https://github.com/NatroTeam/NatroMacro, GPL-3.0).
SetName("CornerXSnake")
SetLength(1)      -- Natro's size: 0.5 is small, 1 medium, 2 very large
SetWidth(1)       -- Natro's width: how many lanes or rounds

local size, reps = Pattern.Length, Pattern.Width
local tile = 4       -- studs in a flower

Walk(Left, 4 * size * tile)
Walk(Forward, 2 * size * tile)
Walk(Right, 8 * size * tile)
Walk(Forward, 2 * size * tile)
Walk(Left, 8 * size * tile)
Walk({Right, Backward}, 8 * size * math.sqrt(2) * tile)
Walk(Left, 8 * size * tile)
Walk(Forward, 2 * size * tile)
Walk(Right, 8 * size * tile)
Walk(Forward, (6.7 * size + 10) * tile)
Walk(Right, (6 + reps) * tile)
Walk({Right, Forward}, 3 * tile)
Walk(Left, (2 + reps) * tile)
Walk(Backward, 5 * tile)
for i = 1, 2 do
    Walk(Left, 8 * size * tile)
    Walk(Backward, 2 * size * tile)
    Walk(Right, 8 * size * tile)
    Walk(Backward, (i + 1) * size * tile)
end
Walk(Left, 8 * size * tile)
Walk({Forward, Right}, 4 * size * math.sqrt(2) * tile)
