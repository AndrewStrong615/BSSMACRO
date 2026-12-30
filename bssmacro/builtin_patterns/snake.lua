-- Lanes from side to side, up the field and down again.
-- From Natro Macro's "Snake" pattern (https://github.com/NatroTeam/NatroMacro, GPL-3.0).
SetName("Snake")
SetLength(1)      -- Natro's size: 0.5 is small, 1 medium, 2 very large
SetWidth(3)       -- Natro's width: how many lanes or rounds

local size, reps = Pattern.Length, Pattern.Width
local tile = 4       -- studs in a flower

local function lanes(side)
    for i = 1, reps do
        Walk(Left, 11 * size * tile)
        Walk(side, tile)
        Walk(Right, 11 * size * tile)
        Walk(side, tile)
    end
end

lanes(Forward)
lanes(Backward)
