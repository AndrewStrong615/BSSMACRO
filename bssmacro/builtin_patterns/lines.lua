-- Lanes up and down, across the field and back again.
-- From Natro Macro's "Lines" pattern (https://github.com/NatroTeam/NatroMacro, GPL-3.0).
SetName("Lines")
SetLength(1)      -- Natro's size: 0.5 is small, 1 medium, 2 very large
SetWidth(3)       -- Natro's width: how many lanes or rounds

local size, reps = Pattern.Length, Pattern.Width
local tile = 4       -- studs in a flower

local function lanes(side)
    for i = 1, reps do
        Walk(Forward, 11 * size * tile)
        Walk(side, tile)
        Walk(Backward, 11 * size * tile)
        Walk(side, tile)
    end
end

lanes(Left)
lanes(Right)
