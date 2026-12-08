-- «Стабилизация», portion 11, step 3 (the user's complaint of 2026-12-04: «у меня не было запушено игра но почему-то
-- оно говорить что в системе игра»): 43.6 remembered as a game any program that drew 3D at 15 % at one look -
-- Telegram and AFO's own engines among the user's real games - and a remembered game kept an install's trial waiting
-- whenever it was on the card. The list is forgotten once: from now on a program is remembered after GAME_LOOKS looks
-- of drawing in a row; Steam's, GOG's and Windows' games and a game's own folder are known by their place as before.
-- The programs moved, the person's choices and the switch stay.
DELETE FROM settings WHERE key = 'gpu.games';
