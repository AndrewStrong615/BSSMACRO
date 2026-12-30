-- Long lanes close together, like the teeth of a fork.
-- From Natro Macro's "Fork" pattern (https://github.com/NatroTeam/NatroMacro, GPL-3.0).
SetName("Fork")
SetLength(1)      -- Natro's size: 0.5 is small, 1 medium, 2 very large
SetWidth(3)       -- Natro's width: how many lanes or rounds

local size, reps = Pattern.Length, Pattern.Width
local tile = 4       -- studs in a flower

local gap = 0.75                            -- flowers between lanes
local slant = gap * math.sqrt(2)
local long = (40 - gap * 16 - slant * 4) / 6 * size

Walk({Left, Backward}, slant * 2 * tile)
Walk(Left, ((reps - 1) * 4 + 2) * gap * tile)
Walk({Left, Forward}, slant * 2 * tile)
for i = 1, reps + 1 do
    Walk(Forward, long * tile)
    Walk(Right, gap * 2 * tile)
    Walk(Backward, long * tile)
    if i <= reps then
        Walk(Right, gap * 2 * tile)
    end
end
