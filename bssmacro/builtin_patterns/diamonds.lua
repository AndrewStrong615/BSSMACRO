-- Diamonds, each a little bigger than the last.
-- From Natro Macro's "Diamonds" pattern (https://github.com/NatroTeam/NatroMacro, GPL-3.0).
SetName("Diamonds")
SetLength(1)      -- Natro's size: 0.5 is small, 1 medium, 2 very large
SetWidth(3)       -- Natro's width: how many lanes or rounds

local size, reps = Pattern.Length, Pattern.Width
local tile = 4       -- studs in a flower

for i = 1, reps do
    local side = (5 * size + i) * tile
    Walk({Forward, Left}, side)
    Walk({Forward, Right}, side)
    Walk({Backward, Right}, side)
    Walk({Backward, Left}, side)
end
