-- Lanes up and down, once across the field and once back.
-- From Natro Macro's "e_lol" pattern (https://github.com/NatroTeam/NatroMacro, GPL-3.0).
SetName("e_lol")
SetLength(1)      -- Natro's size: 0.5 is small, 1 medium, 2 very large
SetWidth(3)       -- Natro's width: how many lanes or rounds

local size, reps = Pattern.Length, Pattern.Width
local tile = 4       -- studs in a flower

local gap = 274 * 9 / 2000                  -- flowers between lanes
local down = 1094 * 9 / 2000 * size

Walk(Left, gap * (reps * 2 + 1) * tile)
Walk(Backward, 5 * size * tile)
for i = 1, reps do
    Walk(Right, gap * tile)
    Walk(Forward, 5 * size * tile)
    Walk(Right, gap * tile)
    Walk(Backward, down * tile)
end
Walk(Left, gap * (reps * 2 + 0.5) * tile)
Walk(Forward, 5 * size * tile)
for i = 1, reps do
    Walk(Right, gap * tile)
    Walk(Backward, down * tile)
    Walk(Right, gap * 1.5 * tile)
    Walk(Forward, 5 * size * tile)
end
