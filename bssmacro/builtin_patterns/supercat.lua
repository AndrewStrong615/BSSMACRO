-- Lanes up and down that pack a small part of the field.
-- From Natro Macro's "SuperCat" pattern (https://github.com/NatroTeam/NatroMacro, GPL-3.0).
SetName("SuperCat")
SetLength(1)      -- Natro's size: 0.5 is small, 1 medium, 2 very large
SetWidth(2)       -- Natro's width: how many lanes or rounds

local size, reps = Pattern.Length, Pattern.Width
local tile = 4       -- studs in a flower

-- Two lanes up and two down, with these steps to the side between them.
local function lanes(side, steps)
    for i = 1, reps do
        Walk(side, steps[1] * size * tile)
        Walk(Forward, 7 * size * tile)
        Walk(side, steps[2] * size * tile)
        Walk(Backward, 6.66 * size * tile)
        Walk(side, steps[3] * size * tile)
        Walk(Forward, 7 * size * tile)
        Walk(side, steps[4] * size * tile)
        Walk(Backward, 6.5 * size * tile)
    end
end

lanes(Left, {1.25, 1.25, 1.25, 2})
lanes(Right, {1.25, 1, 1.25, 1.25})
