"""WoW words for CF Buttons and Voice: the speech engines learn the game.

Two halves, for every engine:

1. A prompt (Whisper only): a few short chat-style lines full of game words,
   given to Whisper as "what was said before" (initial_prompt), plus the
   player's own words as faster-whisper hotwords. Whisper then spells
   Orgrimmar, Zul'Gurub and LFG the game's way. It reads at most ~223 tokens
   of it, and every prompt token is room the answer doesn't get, so
   build_prompt keeps the whole thing within PROMPT_TOKENS.
2. A correction pass after recognition (Whisper and Parakeet): a short list
   of known mishearings ("zoo gurub" -> "Zul'Gurub"), spelled-out letters
   ("L F G" -> "LFG"), and a careful fuzzy match of 1 - 4 words against the
   game's names ("ore grimmar" -> "Orgrimmar", "el win forest" -> "Elwynn
   Forest"). It only touches words that look like a game name; plain
   English is left alone (see correct()).

Pure Python (re + difflib), nothing to download.
"""
import difflib
import re

# ---------------------------------------------------------------- the words
# (Classic era spelling, as the game writes it)

CLASSES = ["Warrior", "Paladin", "Hunter", "Rogue", "Priest", "Shaman", "Mage", "Warlock", "Druid"]

SPECS = ["Arms", "Fury", "Protection", "Holy", "Retribution", "Beast Mastery", "Marksmanship", "Survival",
         "Assassination", "Combat", "Subtlety", "Discipline", "Shadow", "Elemental", "Enhancement",
         "Restoration", "Arcane", "Fire", "Frost", "Affliction", "Demonology", "Destruction", "Balance", "Feral"]

RACES = ["Human", "Dwarf", "Night Elf", "Gnome", "Orc", "Undead", "Forsaken", "Tauren", "Troll"]

CITIES = ["Stormwind", "Stormwind City", "Ironforge", "Darnassus", "Orgrimmar", "Undercity", "Thunder Bluff",
          "Booty Bay", "Gadgetzan", "Ratchet", "Everlook", "Light's Hope Chapel", "Cenarion Hold", "Goldshire",
          "Crossroads", "Southshore", "Tarren Mill", "Menethil Harbor", "Auberdine", "Astranaar", "Theramore",
          "Kharanos", "Razor Hill", "Brill", "Sepulcher", "Hammerfall", "Refuge Pointe", "Stonard", "Nethergarde Keep",
          "Thorium Point", "Chillwind Camp", "Bloodvenom Post", "Camp Mojache", "Feathermoon Stronghold"]

ZONES = ["Elwynn Forest", "Westfall", "Redridge Mountains", "Duskwood", "Stranglethorn Vale", "Dun Morogh",
         "Loch Modan", "Wetlands", "Teldrassil", "Darkshore", "Ashenvale", "Durotar", "Mulgore", "The Barrens",
         "Tirisfal Glades", "Silverpine Forest", "Hillsbrad Foothills", "Alterac Mountains", "Arathi Highlands",
         "Badlands", "Searing Gorge", "Burning Steppes", "Blasted Lands", "Swamp of Sorrows", "Deadwind Pass",
         "Hinterlands", "Western Plaguelands", "Eastern Plaguelands", "Stonetalon Mountains", "Desolace",
         "Thousand Needles", "Dustwallow Marsh", "Feralas", "Tanaris", "Un'Goro Crater", "Felwood", "Azshara",
         "Winterspring", "Silithus", "Moonglade", "Blackrock Mountain", "Ahn'Qiraj", "Alterac Valley",
         "Arathi Basin", "Warsong Gulch", "Deeprun Tram", "Caverns of Time", "Emerald Dream"]

DUNGEONS = ["Ragefire Chasm", "Wailing Caverns", "Deadmines", "Shadowfang Keep", "Blackfathom Deeps", "Stockade",
            "Gnomeregan", "Razorfen Kraul", "Razorfen Downs", "Scarlet Monastery", "Uldaman", "Zul'Farrak",
            "Maraudon", "Sunken Temple", "Temple of Atal'Hakkar", "Blackrock Depths", "Lower Blackrock Spire",
            "Upper Blackrock Spire", "Blackrock Spire", "Dire Maul", "Stratholme", "Scholomance"]

RAIDS = ["Molten Core", "Onyxia's Lair", "Blackwing Lair", "Zul'Gurub", "Ruins of Ahn'Qiraj",
         "Temple of Ahn'Qiraj", "Naxxramas"]

BOSSES = ["Ragnaros", "Onyxia", "Nefarian", "Hakkar", "C'Thun", "Kel'Thuzad", "Lucifron", "Magmadar",
          "Gehennas", "Garr", "Baron Geddon", "Shazzrah", "Sulfuron Harbinger", "Golemagg", "Majordomo Executus",
          "Razorgore", "Vaelastrasz", "Broodlord Lashlayer", "Firemaw", "Ebonroc", "Flamegor", "Chromaggus",
          "High Priestess Jeklik", "Venoxis", "Mar'li", "Bloodlord Mandokir", "Jin'do", "Thekal", "Arlokk",
          "Gahz'ranka", "Ossirian", "Kurinnaxx", "Rajaxx", "Moam", "Buru", "Ayamiss", "Skeram", "Sartura",
          "Fankriss", "Viscidus", "Huhuran", "Twin Emperors", "Ouro", "Anub'Rekhan", "Faerlina", "Maexxna",
          "Noth", "Heigan", "Loatheb", "Razuvious", "Gothik", "Four Horsemen", "Patchwerk", "Grobbulus", "Gluth",
          "Thaddius", "Sapphiron", "Edwin VanCleef", "Mutanus", "Arugal", "Herod", "Whitemane", "Mograine",
          "Baron Rivendare", "Darkmaster Gandling", "Rattlegore", "Ras Frostwhisper", "Kirtonos", "Jandice Barov",
          "Emperor Thaurissan", "General Drakkisath", "Rend Blackhand", "Gyth", "Princess Theradras",
          "King Gordok", "Immol'thar", "Tendris Warpwood", "Prince Tortheldrin", "Taragaman", "Azuregos",
          "Lord Kazzak", "Ysondre", "Lethon", "Emeriss", "Taerar"]

NPCS = ["Thrall", "Jaina Proudmoore", "Sylvanas", "Cairne Bloodhoof", "Vol'jin", "Magni Bronzebeard",
        "Tyrande Whisperwind", "Bolvar Fordragon", "Anduin Wrynn", "Varian Wrynn", "Hogger", "Mankrik",
        "Gelkis", "Fandral Staghelm", "Rexxar", "Nat Pagle", "Molthor", "Bloodsail Buccaneers", "Defias",
        "Scarlet Crusade", "Argent Dawn", "Cenarion Circle", "Timbermaw", "Thorium Brotherhood", "Hydraxian Waterlords",
        "Zandalar Tribe", "Brood of Nozdormu", "Murloc", "Kobold", "Gnoll", "Furbolg", "Centaur", "Quilboar", "Harpy",
        "Scourge", "Burning Legion"]

SPELLS = {
    "Warrior": ["Sunder Armor", "Taunt", "Mocking Blow", "Challenging Shout", "Battle Shout", "Demoralizing Shout",
                "Intimidating Shout", "Thunder Clap", "Heroic Strike", "Mortal Strike", "Bloodthirst", "Whirlwind",
                "Execute", "Charge", "Intercept", "Pummel", "Shield Bash", "Shield Slam", "Shield Block",
                "Shield Wall", "Last Stand", "Berserker Rage", "Recklessness", "Revenge", "Cleave", "Hamstring",
                "Overpower", "Rend", "Battle Stance", "Defensive Stance", "Berserker Stance"],
    "Paladin": ["Blessing of Kings", "Blessing of Might", "Blessing of Wisdom", "Blessing of Salvation",
                "Blessing of Light", "Blessing of Sanctuary", "Blessing of Freedom", "Blessing of Protection",
                "Blessing of Sacrifice", "Greater Blessing of Kings", "Greater Blessing of Might",
                "Greater Blessing of Wisdom", "Greater Blessing of Salvation", "Holy Light", "Flash of Light",
                "Lay on Hands", "Divine Shield", "Divine Protection", "Divine Intervention", "Hammer of Justice",
                "Hammer of Wrath", "Consecration", "Judgement", "Seal of Righteousness", "Seal of Command",
                "Seal of the Crusader", "Seal of Wisdom", "Seal of Light", "Cleanse", "Purify", "Righteous Fury",
                "Devotion Aura", "Retribution Aura", "Concentration Aura", "Fire Resistance Aura",
                "Frost Resistance Aura", "Shadow Resistance Aura", "Sanctity Aura", "Holy Shock", "Redemption"],
    "Hunter": ["Hunter's Mark", "Aimed Shot", "Multi-Shot", "Arcane Shot", "Serpent Sting", "Viper Sting",
               "Scorpid Sting", "Tranquilizing Shot", "Concussive Shot", "Feign Death", "Freezing Trap",
               "Frost Trap", "Explosive Trap", "Immolation Trap", "Aspect of the Hawk", "Aspect of the Monkey",
               "Aspect of the Cheetah", "Aspect of the Pack", "Aspect of the Wild", "Trueshot Aura",
               "Rapid Fire", "Bestial Wrath", "Mend Pet", "Revive Pet", "Call Pet", "Tame Beast", "Wing Clip",
               "Scatter Shot", "Distracting Shot", "Volley", "Misdirection"],
    "Rogue": ["Sap", "Vanish", "Sprint", "Kick", "Gouge", "Blind", "Cheap Shot", "Kidney Shot", "Backstab",
              "Sinister Strike", "Eviscerate", "Slice and Dice", "Expose Armor", "Stealth", "Evasion",
              "Blade Flurry", "Adrenaline Rush", "Cold Blood", "Preparation", "Ambush", "Garrote", "Rupture",
              "Feint", "Distract", "Pick Pocket", "Pick Lock", "Instant Poison", "Deadly Poison", "Crippling Poison",
              "Mind-numbing Poison", "Wound Poison"],
    "Priest": ["Power Word: Fortitude", "Prayer of Fortitude", "Power Word: Shield", "Shadow Word: Pain",
               "Flash Heal", "Greater Heal", "Lesser Heal", "Renew", "Prayer of Healing", "Psychic Scream", "Fade",
               "Mind Control", "Mind Flay", "Mind Blast", "Mind Soothe", "Mind Vision", "Shackle Undead",
               "Dispel Magic", "Abolish Disease", "Cure Disease", "Inner Fire", "Shadowform", "Vampiric Embrace",
               "Silence", "Holy Nova", "Power Infusion", "Inner Focus", "Divine Spirit", "Prayer of Spirit",
               "Shadow Protection", "Fear Ward", "Levitate", "Resurrection", "Smite", "Holy Fire", "Desperate Prayer"],
    "Shaman": ["Chain Heal", "Healing Wave", "Lesser Healing Wave", "Lightning Bolt", "Chain Lightning",
               "Earth Shock", "Frost Shock", "Flame Shock", "Purge", "Windfury Weapon", "Rockbiter Weapon",
               "Flametongue Weapon", "Frostbrand Weapon", "Windfury Totem", "Grace of Air Totem",
               "Strength of Earth Totem", "Mana Spring Totem", "Mana Tide Totem", "Healing Stream Totem",
               "Tremor Totem", "Grounding Totem", "Searing Totem", "Fire Nova Totem", "Magma Totem",
               "Stoneskin Totem", "Earthbind Totem", "Poison Cleansing Totem", "Disease Cleansing Totem",
               "Windwall Totem", "Tranquil Air Totem", "Nature Resistance Totem", "Fire Resistance Totem",
               "Frost Resistance Totem", "Reincarnation", "Ankh", "Ghost Wolf", "Lightning Shield",
               "Elemental Mastery", "Nature's Swiftness", "Stormstrike", "Ancestral Spirit", "Astral Recall",
               "Water Walking", "Water Breathing", "Far Sight", "Cure Poison", "Cure Disease"],
    "Mage": ["Fireball", "Frostbolt", "Polymorph", "Pyroblast", "Scorch", "Fire Blast", "Flamestrike",
             "Blast Wave", "Combustion", "Arcane Missiles", "Arcane Explosion", "Arcane Intellect",
             "Arcane Brilliance", "Arcane Power", "Presence of Mind", "Frost Nova", "Cone of Cold", "Blizzard",
             "Ice Block", "Ice Barrier", "Cold Snap", "Counterspell", "Evocation", "Blink", "Slow Fall",
             "Remove Lesser Curse", "Dampen Magic", "Amplify Magic", "Mage Armor", "Ice Armor", "Frost Armor",
             "Mana Shield", "Fire Ward", "Frost Ward", "Conjure Water", "Conjure Food", "Conjure Mana Ruby",
             "Conjure Mana Citrine", "Conjure Mana Jade", "Conjure Mana Agate", "Detect Magic",
             "Teleport: Stormwind", "Teleport: Ironforge", "Teleport: Darnassus", "Teleport: Orgrimmar",
             "Teleport: Undercity", "Teleport: Thunder Bluff", "Portal: Stormwind", "Portal: Ironforge",
             "Portal: Darnassus", "Portal: Orgrimmar", "Portal: Undercity", "Portal: Thunder Bluff"],
    "Warlock": ["Shadow Bolt", "Corruption", "Curse of Agony", "Curse of Tongues", "Curse of Recklessness",
                "Curse of the Elements", "Curse of Shadow", "Curse of Weakness", "Curse of Doom",
                "Curse of Exhaustion", "Life Tap", "Dark Pact", "Soulstone", "Soulstone Resurrection",
                "Healthstone", "Create Healthstone", "Create Soulstone", "Fear", "Banish", "Howl of Terror",
                "Death Coil", "Drain Life", "Drain Mana", "Drain Soul", "Immolate", "Searing Pain", "Hellfire",
                "Rain of Fire", "Soul Fire", "Conflagrate", "Shadowburn", "Siphon Life", "Enslave Demon",
                "Eye of Kilrogg", "Unending Breath", "Detect Invisibility", "Ritual of Summoning", "Ritual of Doom",
                "Summon Imp", "Summon Voidwalker", "Summon Succubus", "Summon Felhunter", "Summon Felsteed",
                "Summon Dreadsteed", "Demon Skin", "Demon Armor", "Fel Domination", "Soul Link",
                "Health Funnel", "Shadow Ward", "Spell Lock", "Devour Magic", "Seduction", "Felhunter",
                "Voidwalker", "Succubus", "Imp", "Infernal", "Doomguard"],
    "Druid": ["Mark of the Wild", "Gift of the Wild", "Thorns", "Rejuvenation", "Regrowth", "Healing Touch",
              "Tranquility", "Innervate", "Rebirth", "Swiftmend", "Nature's Swiftness", "Moonfire", "Starfire",
              "Wrath", "Insect Swarm", "Hurricane", "Entangling Roots", "Hibernate", "Faerie Fire",
              "Faerie Fire (Feral)", "Remove Curse", "Abolish Poison", "Cure Poison", "Barkskin", "Dash",
              "Prowl", "Bear Form", "Dire Bear Form", "Cat Form", "Travel Form", "Aquatic Form", "Moonkin Form",
              "Feral Charge", "Ferocious Bite", "Rip", "Shred", "Rake", "Claw", "Ravage", "Pounce", "Maul",
              "Swipe", "Growl", "Bash", "Enrage", "Frenzied Regeneration", "Challenging Roar", "Demoralizing Roar",
              "Tiger's Fury", "Omen of Clarity", "Teleport: Moonglade"],
}

PROFESSIONS = ["Alchemy", "Blacksmithing", "Enchanting", "Engineering", "Herbalism", "Leatherworking", "Mining",
               "Skinning", "Tailoring", "Cooking", "First Aid", "Fishing", "Weaponsmith", "Armorsmith",
               "Goblin Engineering", "Gnomish Engineering", "Dragonscale Leatherworking", "Elemental Leatherworking",
               "Tribal Leatherworking"]

ITEMS = ["Hearthstone", "Thunderfury", "Sulfuras", "Ashkandi", "Atiesh", "Benediction", "Anathema",
         "Ashbringer", "Corrupted Ashbringer", "Onyxia Scale Cloak", "Lionheart Helm", "Hand of Ragnaros",
         "Major Healing Potion", "Major Mana Potion", "Superior Healing Potion", "Superior Mana Potion",
         "Greater Healing Potion", "Mana Potion", "Healing Potion", "Free Action Potion",
         "Limited Invulnerability Potion", "Greater Fire Protection Potion", "Greater Shadow Protection Potion",
         "Greater Nature Protection Potion", "Greater Frost Protection Potion", "Greater Arcane Protection Potion",
         "Flask of the Titans", "Flask of Supreme Power", "Flask of Distilled Wisdom", "Flask of Chromatic Resistance",
         "Elixir of the Mongoose", "Elixir of Giants", "Elixir of Fortitude", "Greater Arcane Elixir",
         "Mageblood Potion", "Major Healthstone", "Whipper Root Tuber", "Night Dragon's Breath",
         "Juju Power", "Juju Might", "Winterfall Firewater", "Rumsey Rum Black Label", "Dense Sharpening Stone",
         "Elemental Sharpening Stone", "Brilliant Wizard Oil", "Brilliant Mana Oil", "Morning Glory Dew",
         "Conjured Crystal Water", "Conjured Sparkling Water", "Runecloth", "Mageweave Cloth", "Silk Cloth",
         "Wool Cloth", "Linen Cloth", "Felcloth", "Mooncloth", "Runecloth Bag", "Mooncloth Bag", "Onyxia Hide Backpack",
         "Thorium Bar", "Arcanite Bar", "Dark Iron Bar", "Mithril Bar", "Truesilver Bar", "Thorium Ore",
         "Mithril Ore", "Truesilver Ore", "Dark Iron Ore", "Elementium Ore", "Arcane Crystal", "Black Lotus",
         "Peacebloom", "Silverleaf", "Earthroot", "Mageroyal", "Briarthorn", "Stranglekelp", "Bruiseweed",
         "Wild Steelbloom", "Kingsblood", "Liferoot", "Fadeleaf", "Goldthorn", "Khadgar's Whisker", "Wintersbite",
         "Firebloom", "Purple Lotus", "Arthas' Tears", "Sungrass", "Blindweed", "Ghost Mushroom", "Gromsblood",
         "Golden Sansam", "Dreamfoil", "Mountain Silversage", "Plaguebloom", "Icecap", "Rugged Leather",
         "Thick Leather", "Devilsaur Leather", "Core Leather", "Enchanted Leather", "Arcane Dust",
         "Illusion Dust", "Greater Eternal Essence", "Large Brilliant Shard", "Nexus Crystal",
         "Righteous Orb", "Essence of Fire", "Essence of Earth", "Essence of Water", "Essence of Air",
         "Essence of Undeath", "Elemental Fire", "Fiery Core", "Lava Core", "Blood of the Mountain",
         "Felcore", "Fel Iron", "Scarab Coffer", "Idol of War", "Zandalarian Hero Charm", "Bijou",
         "Primal Hakkari Idol", "Coin of Zandalar", "Nightfin Soup", "Mighty Rage Potion",
         "Gordok Green Grog", "Dirge's Kickin' Chimaerok Chops", "Tender Wolf Steak", "Smoked Desert Dumplings",
         "Grilled Squid", "Riding Turtle", "Swift Razzashi Raptor", "Swift Zulian Tiger", "Deathcharger's Reins",
         "Epic Mount", "Gryphon", "Wind Rider", "Kodo", "Raptor", "Nightsaber", "Mechanostrider", "Ram",
         "Skeletal Horse", "Felsteed", "Dreadsteed", "Charger", "Warhorse"]

REAGENTS = ["Soul Shard", "Symbol of Kings", "Symbol of Divinity", "Rune of Portals", "Rune of Teleportation",
            "Light Feather", "Holy Candle", "Sacred Candle", "Wild Thornroot", "Wild Berries", "Ironwood Seed",
            "Maple Seed", "Stranglethorn Seed", "Ashwood Seed", "Hornbeam Seed", "Arcane Powder", "Fish Oil",
            "Shiny Fish Scales", "Infernal Stone", "Demonic Figurine", "Flash Powder", "Blinding Powder",
            "Thieves' Tools", "Earth Totem", "Fire Totem", "Water Totem", "Air Totem"]

PVP = ["Horde", "Alliance", "Warsong Gulch", "Arathi Basin", "Alterac Valley", "Battleground", "Honor",
       "Battlemaster", "Grand Marshal", "High Warlord", "Field Marshal", "Warlord", "Blood Guard", "Knight-Captain",
       "Stone Guard", "Legionnaire", "Champion", "Lieutenant General", "Knight-Champion"]

PLACES_MISC = ["Auction House", "Flight Master", "Innkeeper", "Darkmoon Faire", "Stranglethorn Fishing Extravaganza",
               "Gurubashi Arena", "Silithid", "Qiraji", "Anubisath", "Dragonkin", "Black Dragonflight",
               "Emerald Dragons", "Blackrock", "Dark Iron", "Hakkari", "Zandalari", "Cenarion Expedition"]

# (10-24 owner's test: "Dalaran", "Arthas" - players say the later games' names too)
LATER = ["Dalaran", "Shattrath", "Silvermoon", "Silvermoon City", "Exodar", "Northrend", "Outland", "Azeroth",
         "Kalimdor", "Eastern Kingdoms", "Pandaria", "Draenor", "Broken Isles", "Shadowlands", "Dragon Isles",
         "Valdrakken", "Oribos", "Boralus", "Dazar'alor", "Icecrown", "Icecrown Citadel", "Karazhan", "Ulduar",
         "Black Temple", "Sunwell", "Hellfire Peninsula", "Nagrand", "Zangarmarsh", "Netherstorm", "Howling Fjord",
         "Borean Tundra", "Dragonblight", "Storm Peaks", "Grizzly Hills", "Arthas", "Lich King", "Illidan",
         "Illidan Stormrage", "Garrosh", "Garrosh Hellscream", "Anduin", "Khadgar", "Deathwing", "Kael'thas",
         "Arthas Menethil", "Uther", "Blood Elf", "Draenei", "Worgen", "Pandaren", "Death Knight",
         "Demon Hunter", "Evoker", "Dracthyr"]

# Said as letters ("L F G", "L.F.G."): joined, lower case -> how chat writes it.
ACRONYMS = {
    "lfg": "LFG", "lfm": "LFM", "lf": "LF", "wts": "WTS", "wtb": "WTB", "wtt": "WTT", "pst": "PST",
    "dps": "DPS", "oom": "OOM", "aoe": "AoE", "cc": "CC", "mt": "MT", "ot": "OT", "hot": "HoT", "dot": "DoT",
    "bop": "BoP", "boe": "BoE", "bis": "BiS", "dkp": "DKP", "ms": "MS", "os": "OS", "pvp": "PvP", "pve": "PvE",
    "bg": "BG", "wsg": "WSG", "ab": "AB", "av": "AV", "ah": "AH", "gm": "GM", "npc": "NPC", "xp": "XP", "hp": "HP",
    "mc": "MC", "bwl": "BWL", "zg": "ZG", "aq": "AQ", "ony": "Ony", "naxx": "Naxx", "brd": "BRD", "ubrs": "UBRS",
    "lbrs": "LBRS", "sfk": "SFK", "sm": "SM", "rfc": "RFC", "rfk": "RFK", "rfd": "RFD", "wc": "WC", "bfd": "BFD",
    "st": "ST", "zf": "ZF", "dm": "DM", "ud": "UD", "sw": "SW", "if": "IF", "tb": "TB", "org": "Org", "stv": "STV",
    "epl": "EPL", "wpl": "WPL", "ss": "SS", "ls": "LS",
    # (chat writes these in lower case)
    "afk": "afk", "brb": "brb", "gg": "gg", "gz": "gz", "ty": "ty", "np": "np", "omw": "omw", "inc": "inc",
    "lol": "lol", "lmao": "lmao", "rofl": "rofl", "idk": "idk", "imo": "imo", "gl": "gl", "hf": "hf", "gj": "gj",
    "wp": "wp", "ofc": "ofc", "tyvm": "tyvm", "nvm": "nvm", "pls": "pls", "plz": "plz", "thx": "thx",
}
# Letters said one by one are joined only into these (and only runs of 2+
# single letters), so "a" and "I" stay words. Short ones that are also
# English words when said as letters ("if", "os", "ah"...) are only joined
# with dots ("I.F."), never from spaced letters.
SPACED_ONLY_IF_LONG = {"if", "os", "ah", "ab", "ls", "sw", "st", "ss", "ms", "lf"}

# Written as one word but in the wrong case: "lfg" / "Aoe" -> "LFG" / "AoE".
# Only ones that are never plain English words.
BARE_CASE = {"lfg", "lfm", "wts", "wtb", "wtt", "pst", "dps", "oom", "aoe", "dkp", "pvp", "pve", "bop", "boe",
             "npc", "bwl", "ubrs", "lbrs", "sfk", "rfc", "rfk", "rfd", "bfd", "wsg", "brd", "zg", "stv", "epl", "wpl"}

# Gamer words: for the prompt (they're already plain words, nothing to fix).
SLANG = ["LFG", "LFM", "WTS", "WTB", "PST", "DPS", "OOM", "AoE", "CC", "MT", "OT", "HoT", "DoT", "add", "pat",
         "wipe", "rez", "buff", "nerf", "aggro", "kite", "ninja", "sheep", "pull", "tank", "heals", "mana", "pot",
         "drink", "inv", "summon", "hearth", "trash", "loot", "need", "greed", "pass", "roll", "boss", "mob",
         "gz", "ty", "np", "omw", "brb", "afk", "inc", "gg", "lol"]

# Known mishearings, said / written -> the game's word. Matched as whole
# words, any case; spaces and hyphens between the words don't matter.
MISHEARD = {
    "zoo gurub": "Zul'Gurub", "zulu gurub": "Zul'Gurub", "zool gurub": "Zul'Gurub", "zul guru": "Zul'Gurub",
    "zoo guru": "Zul'Gurub", "zul gurob": "Zul'Gurub", "zul grub": "Zul'Gurub", "zoo grub": "Zul'Gurub",
    "ore grimmar": "Orgrimmar", "or grimmar": "Orgrimmar", "org rimmar": "Orgrimmar", "orgrimar": "Orgrimmar",
    "organ grimmar": "Orgrimmar", "ogrimmar": "Orgrimmar", "org grimmar": "Orgrimmar", "ore grimar": "Orgrimmar",
    "or grimar": "Orgrimmar", "organ grimer": "Orgrimmar", "orgrimmer": "Orgrimmar",
    "el win forest": "Elwynn Forest", "elwin forest": "Elwynn Forest", "elwyn forest": "Elwynn Forest",
    "el wynn forest": "Elwynn Forest", "elvin forest": "Elwynn Forest", "el win": "Elwynn", "elwin": "Elwynn",
    "elwyn": "Elwynn",
    "dead mines": "Deadmines", "dead mine": "Deadmines",
    "silly thus": "Silithus", "sillithus": "Silithus", "silithis": "Silithus", "silly this": "Silithus",
    "tan aris": "Tanaris", "tanaras": "Tanaris", "tanarus": "Tanaris",
    "un goro": "Un'Goro", "ungoro": "Un'Goro", "uno goro": "Un'Goro", "un gorro": "Un'Goro", "on goro": "Un'Goro",
    "naxx ramas": "Naxxramas", "nax ramas": "Naxxramas", "naxramas": "Naxxramas", "nacks ramas": "Naxxramas",
    "nax": "Naxx", "nacks": "Naxx",
    "skolomance": "Scholomance", "scolomance": "Scholomance", "school omance": "Scholomance",
    "scholo mance": "Scholomance", "school o mance": "Scholomance", "scholo": "Scholo",
    "strat home": "Stratholme", "strath home": "Stratholme", "strath holm": "Stratholme",
    "stratholm": "Stratholme", "strath holme": "Stratholme", "strat holme": "Stratholme",
    "mara don": "Maraudon", "marodon": "Maraudon", "mauradon": "Maraudon", "marauder don": "Maraudon",
    "zul far rack": "Zul'Farrak", "zul farak": "Zul'Farrak", "zoo farrak": "Zul'Farrak", "zul farrack": "Zul'Farrak",
    "zoo far rack": "Zul'Farrak", "zul far rak": "Zul'Farrak",
    "ulda man": "Uldaman", "uldman": "Uldaman", "old a man": "Uldaman", "ulduman": "Uldaman",
    "gnome regan": "Gnomeregan", "nomeregan": "Gnomeregan", "gnomer again": "Gnomeregan", "nomer again": "Gnomeregan",
    "gnomer": "Gnomer",
    "rage fire chasm": "Ragefire Chasm", "rage fire": "Ragefire", "wailing caves": "Wailing Caverns",
    "shadow fang": "Shadowfang", "razor fen": "Razorfen", "black fathom": "Blackfathom", "dire mall": "Dire Maul",
    "dire mole": "Dire Maul", "stockades": "Stockade",
    "black wing lair": "Blackwing Lair", "black wing": "Blackwing", "molten cor": "Molten Core",
    "black rock depths": "Blackrock Depths", "black rock spire": "Blackrock Spire", "black rock": "Blackrock",
    "on axia": "Onyxia", "onyx ia": "Onyxia", "oniksia": "Onyxia", "onixia": "Onyxia", "onyxias": "Onyxia's",
    "rag na ros": "Ragnaros", "ragnarous": "Ragnaros", "rag naros": "Ragnaros", "ragna ros": "Ragnaros",
    "c thun": "C'Thun", "see thun": "C'Thun", "sea thun": "C'Thun", "cthun": "C'Thun", "ke thun": "C'Thun",
    "see thoon": "C'Thun",
    "kel thuzad": "Kel'Thuzad", "kel thu zad": "Kel'Thuzad", "kelthuzad": "Kel'Thuzad", "kel'thuzad": "Kel'Thuzad",
    "kill thuzad": "Kel'Thuzad", "kel tuzad": "Kel'Thuzad",
    "van cleef": "VanCleef", "vancleef": "VanCleef", "van cleave": "VanCleef", "man krik": "Mankrik",
    "mank rik": "Mankrik", "mankrick": "Mankrik",
    "dar nassus": "Darnassus", "darnasus": "Darnassus", "darnassis": "Darnassus", "darn assus": "Darnassus",
    "thunder bluf": "Thunder Bluff", "under city": "Undercity", "iron forge": "Ironforge",
    "ashen veil": "Ashenvale", "ashen vale": "Ashenvale", "ash and vale": "Ashenvale", "durotarr": "Durotar",
    "duro tar": "Durotar", "mull gore": "Mulgore", "mulgor": "Mulgore", "tirisfall": "Tirisfal",
    "terrace fall": "Tirisfal", "teldrasil": "Teldrassil", "tell drassil": "Teldrassil", "fair alas": "Feralas",
    "feral us": "Feralas", "aszhara": "Azshara", "as shara": "Azshara",
    "strangle thorn": "Stranglethorn", "red ridge": "Redridge", "dusk wood": "Duskwood", "west fall": "Westfall",
    "dun morog": "Dun Morogh", "dun morrow": "Dun Morogh", "done morogh": "Dun Morogh",
    "lock modan": "Loch Modan", "loch modern": "Loch Modan", "lock modern": "Loch Modan",
    "tauran": "Tauren", "toren": "Tauren", "taurens": "Tauren", "torin": "Tauren", "torrin": "Tauren",
    "tourn": "Tauren", "taurin": "Tauren", "toran": "Tauren", "a torrens": "a Tauren", "the torrens": "the Tauren",
    "a tarn": "a Tauren", "a turin": "a Tauren",
    "nightle": "night elf", "night elfs": "night elves", "nightelf": "night elf", "nightelves": "night elves",
    "blood elfs": "blood elves", "dranei": "Draenei", "drenai": "Draenei", "dren eye": "Draenei",
    # (10-24 Parakeet and Whisper on real and spoken tests)
    "ordermeyer": "Orgrimmar", "order meyer": "Orgrimmar", "or grimmer": "Orgrimmar", "ord rimmer": "Orgrimmar",
    "org rimmer": "Orgrimmar", "ore grimmer": "Orgrimmar", "orgrimer": "Orgrimmar", "orgrimmer": "Orgrimmar",
    "zulgarub": "Zul'Gurub", "zul garub": "Zul'Gurub", "zul garov": "Zul'Gurub", "zol grab": "Zul'Gurub",
    "zol gurab": "Zul'Gurub", "zol gurub": "Zul'Gurub", "zul gurab": "Zul'Gurub", "zulgurab": "Zul'Gurub",
    "zolgarab": "Zul'Gurub", "zol garab": "Zul'Gurub", "zul grab": "Zul'Gurub",
    "skullomance": "Scholomance", "skolo man": "Scholomance", "skolo mance": "Scholomance", "skull o mance": "Scholomance",
    "stradhalm": "Stratholme", "strat holm": "Stratholme", "stradholm": "Stratholme",
    "dalarin": "Dalaran", "dollar ran": "Dalaran", "dal aran": "Dalaran", "dalron": "Dalaran", "dalaron": "Dalaran",
    "undersitting": "Undercity", "elwind forest": "Elwynn Forest", "elwind": "Elwynn", "storm wind": "Stormwind",
    "shatter ath": "Shattrath", "shat rath": "Shattrath", "arthas's": "Arthas's", "illidin": "Illidan",
    "ill a dan": "Illidan",
    "war lock": "warlock", "pala din": "paladin", "pal a din": "paladin", "sha man": "shaman",
    "polly morph": "Polymorph", "poly morph": "Polymorph", "frost bolt": "Frostbolt", "fire ball": "Fireball",
    "power word fort": "Power Word: Fortitude", "power word shield": "Power Word: Shield",
    "shadow word pain": "Shadow Word: Pain", "sunder armour": "Sunder Armor", "expose armour": "Expose Armor",
    "enervate": "Innervate",
    "hearth stone": "Hearthstone", "soul stone": "Soulstone", "health stone": "Healthstone",
    "run cloth": "Runecloth", "rune cloth": "Runecloth", "rune clothe": "Runecloth",
    "thunder fury": "Thunderfury", "sulfur us": "Sulfuras",
    # chat words
    "manna": "mana", "manna pot": "mana pot", "agro": "aggro", "agroed": "aggroed", "aggrod": "aggroed",
    "rezz": "rez", "need a heel": "need a heal", "heel me": "heal me", "heel please": "heal please",
    "heel pls": "heal pls", "need heels": "need heals", "need heel": "need heal", "no heels": "no heals",
    "gee gee": "gg", "gee zed": "gz", "oh oh em": "OOM", "dee pee ess": "DPS",
}

# Plain English single words (the game's own, and ones that sound like a
# game name): never changed by a near miss, and never re-cased. A game word
# that's English (Taunt, Charge, Horde) stays in the prompt but the fix pass
# leaves it as said. (Checked against Whisper's own word list; test_core.py.)
ENGLISH = {
    "alchemy", "alliance", "ambush", "bash", "battleground", "blind", "blink", "blizzard", "brill", "champion",
    "charge", "charger", "claw", "combustion", "cooking", "corruption", "dash", "distract", "dwarf", "engineering",
    "evasion", "execute", "fade", "fear", "fishing", "forsaken", "gnome", "hamstring", "honor", "horde", "human",
    "hurricane", "imp", "intercept", "judgement", "kick", "maul", "mining", "orc", "overpower", "preparation",
    "purge", "rake", "ram", "rebirth", "redemption", "rend", "renew", "resurrection", "revenge", "rip", "rupture",
    "sap", "scourge", "shred", "silence", "sprint", "stealth", "swipe", "taunt", "troll", "undead", "vanish",
    "volley", "wetlands", "whirlwind", "wrath",
    "cleave", "smite", "thorns", "prowl", "growl", "ravage", "pounce", "enrage", "feint", "garrote", "banish",
    "seduction", "infernal", "tranquility", "barkskin", "cleanse", "purify", "consecration", "levitate",
    "reincarnation", "ankh", "evocation", "scorch", "warlord", "legionnaire", "crossroads", "ratchet", "badlands",
    "hinterlands", "raptor", "warhorse", "gryphon", "harpy", "centaur", "kobold", "gnoll", "anathema",
    "benediction", "sepulcher", "bijou", "icecap", "skinning", "tailoring", "herbalism", "leatherworking",
    "blacksmithing", "warrior", "paladin", "hunter", "rogue", "priest", "shaman", "mage", "warlock", "druid",
    "recklessness", "pummel", "misdirection", "hibernate", "rejuvenation", "regrowth", "stockade", "thrall",
    "weaponsmith", "armorsmith", "succubus", "battlemaster", "silithid", "dragonkin", "kodo",
    # heard words that sit close to a name
    "desolate", "hacker", "hackers", "organism", "ferals", "marathon", "nefarious", "ragnarok", "silicon",
    "tanners", "stratum", "maraud", "marauder", "gnomes", "onyx", "scholar", "scholars", "romance", "mankind",
    "naxos", "durable", "gothic", "ashen", "under", "thunder", "dusk", "west", "storm", "iron", "dead", "mines", "black",
    "rock", "molten", "core", "wailing", "caverns", "shadow", "fang", "keep", "dire", "temple", "sunken",
}

try:
    from wow_english import WORDS as _COMMON
except Exception:  # (the fix still works without it, more carefully)
    _COMMON = frozenset()


def common(word):
    """A plain English word (or a scrap of one or two letters)."""
    w = re.sub(r"[^a-z]", "", str(word).lower().replace("'s", ""))
    return len(w) <= 2 or w in ENGLISH or w in _COMMON


def _squash(text):
    """Letters and digits only, lower case: "Zul'Gurub" -> "zulgurub"."""
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def phonetic(text):
    """A rough sound key, so spellings that sound the same meet:
    "Elwynn" / "elwin", "Zul'Farrak" / "zulfarak"."""
    s = _squash(text)
    if not s:
        return ""
    for a, b in (("ph", "f"), ("ck", "k"), ("qu", "kw"), ("q", "k"), ("x", "ks"), ("c", "k"), ("z", "s"),
                 ("y", "i"), ("ee", "i"), ("oo", "u"), ("ou", "u"), ("au", "o"), ("ea", "i"), ("ie", "i")):
        s = s.replace(a, b)
    s = s[0] + s[1:].replace("h", "")
    s = re.sub(r"(.)\1+", r"\1", s)  # doubled letters
    return s


def all_terms():
    """Every game word (for the fix pass), each once."""
    out = []
    for group in (CITIES, ZONES, DUNGEONS, RAIDS, BOSSES, NPCS, LATER, PROFESSIONS, ITEMS, REAGENTS, PVP, PLACES_MISC, RACES):
        out.extend(group)
    for spells in SPELLS.values():
        out.extend(spells)
    seen, terms = set(), []
    for t in out:
        if t.lower() not in seen:
            seen.add(t.lower())
            terms.append(t)
    return terms


def clean_custom(words):
    """The player's own words (a list, or text with one per line / commas):
    plain characters, no blanks, each once, at most 200, each up to 40 long."""
    if isinstance(words, str):
        words = re.split(r"[\r\n,;]+", words)
    out, seen = [], set()
    for w in words or []:
        if not isinstance(w, str):
            continue
        w = "".join(ch for ch in w if 32 <= ord(ch) < 127 and ch not in "|[]()")
        w = " ".join(w.split())[:40]
        if w and _squash(w) and w.lower() not in seen:
            seen.add(w.lower())
            out.append(w)
        if len(out) >= 200:
            break
    return out


class Index:
    """The words to fix towards, looked up by squashed spelling and sound."""

    def __init__(self, custom=()):
        self.exact = {}      # squashed -> canonical
        self.sound = {}      # phonetic -> canonical (long words only)
        self.by_letter = {}  # phonetic first letter -> [(squashed, phonetic, canonical, words)]
        terms = list(clean_custom(custom))
        self.custom = {_squash(t) for t in terms}
        # names (places, bosses, people, items...) get their capitals back when
        # said in lower case; spells and the like only when spelt differently
        # ("frost bolt" -> "Frostbolt", but "cheap shot" stays as said)
        self.proper = set(self.custom)
        for group in (CITIES, ZONES, DUNGEONS, RAIDS, BOSSES, NPCS, LATER, ITEMS, PLACES_MISC):
            self.proper.update(_squash(t) for t in group)
        terms += all_terms()
        for term in terms:
            sq = _squash(term)
            if not sq or sq in self.exact:
                continue
            self.exact[sq] = term
            ph = phonetic(term)
            single_english = len(term.split()) == 1 and sq in ENGLISH and sq not in self.custom
            if len(sq) >= 6 and not single_english:
                self.sound.setdefault(ph, term)
            if not single_english:
                self.by_letter.setdefault(ph[:1], []).append((sq, ph, term, len(term.split())))


_DEFAULT_INDEX = None


def index_for(custom=()):
    global _DEFAULT_INDEX
    custom = tuple(clean_custom(custom))
    if not custom:
        if _DEFAULT_INDEX is None:
            _DEFAULT_INDEX = Index()
        return _DEFAULT_INDEX
    return _cached_custom(custom)


_CUSTOM_CACHE = {}


def _cached_custom(custom):
    if custom not in _CUSTOM_CACHE:
        if len(_CUSTOM_CACHE) > 4:
            _CUSTOM_CACHE.clear()
        _CUSTOM_CACHE[custom] = Index(custom)
    return _CUSTOM_CACHE[custom]


# words that never start or end a near-miss match (they glue onto names)
STOP = {"a", "an", "the", "to", "of", "in", "on", "at", "and", "or", "for", "is", "it", "me", "my", "we", "you",
        "i", "im", "i'm", "us", "be", "go", "so", "up", "do", "no", "yes", "he", "she", "they", "this", "that",
        "with", "from", "by", "as", "are", "was", "will", "can", "get", "got", "need", "have", "has", "our", "your",
        "his", "her", "their", "there", "here", "then", "than", "but", "not", "all", "any", "one", "two", "lets",
        "let's", "who", "what", "where", "when", "how", "pls", "please", "now", "just", "some", "more", "into"}

_TOKEN = re.compile(r"[A-Za-z0-9]+(?:'[A-Za-z]+)*'?")


def _tokens(text):
    """[(start, end, word)]"""
    return [(m.start(), m.end(), m.group(0)) for m in _TOKEN.finditer(text)]


def _apply_misheard(text):
    for said in sorted(MISHEARD, key=len, reverse=True):
        canon = MISHEARD[said]
        parts = [re.escape(p) for p in said.split()]
        pattern = r"(?<![A-Za-z0-9'])" + r"[\s\-]+".join(parts) + r"(?![A-Za-z0-9'])"
        text = re.sub(pattern, lambda m, c=canon: _keep_start(m.group(0), c), text, flags=re.IGNORECASE)
    return text


def _keep_start(original, canon):
    """A lower-case chat word (rez, aggro) keeps a capital the speaker's
    sentence gave it ("Agro" at the start -> "Aggro")."""
    if canon[:1].islower() and original[:1].isupper():
        return canon[:1].upper() + canon[1:]
    return canon


def _letters(text):
    """Spelled-out letters joined: "L F G" / "L.F.G." -> "LFG", "o o m" -> "OOM"."""
    toks = _tokens(text)
    out, pos, i = [], 0, 0
    while i < len(toks):
        # a run of single letters with only spaces / dots / hyphens between
        j = i
        dotted = False
        while j + 1 < len(toks) and len(toks[j][2]) == 1 and len(toks[j + 1][2]) == 1:
            sep = text[toks[j][1]:toks[j + 1][0]]
            if not re.fullmatch(r"[ .\-]{1,3}", sep):
                break
            dotted = dotted or "." in sep
            j += 1
        if j > i and len(toks[i][2]) == 1:
            # the longest known word inside the run, from each start
            k = i
            while k <= j:
                best = None
                for end in range(j, k, -1):
                    joined = "".join(t[2] for t in toks[k:end + 1]).lower()
                    if joined in ACRONYMS and (dotted or len(joined) >= 3 or joined not in SPACED_ONLY_IF_LONG):
                        best = end
                        break
                if best is None:
                    k += 1
                    continue
                joined = "".join(t[2] for t in toks[k:best + 1]).lower()
                start, end_pos = toks[k][0], toks[best][1]
                after = text[end_pos:]
                # "L.F.G. now": the last dot goes too, unless it ends the line
                if dotted and after.startswith(".") and after[1:].strip():
                    end_pos += 1
                out.append(text[pos:start])
                out.append(ACRONYMS[joined])
                pos = end_pos
                k = best + 1
            i = j + 1
            continue
        i += 1
    out.append(text[pos:])
    return "".join(out)


def _bare_case(text):
    def fix(m):
        word = m.group(0)
        low = word.lower()
        return ACRONYMS[low] if low in BARE_CASE else word
    return re.sub(r"(?<![A-Za-z0-9'])[A-Za-z]{2,4}(?![A-Za-z0-9'])", fix, text)


def _skeleton(ph):
    """A sound key without its vowels: first letter, then the consonants."""
    return ph[:1] + re.sub(r"[aeiou]", "", ph[1:])


def _score(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def _fuzzy(text, index):
    """1 - 4 heard words that make a game name: joined exactly ("dead
    mines"), sounding the same ("el win forest"), or a near miss ("ore
    grimmar"). Careful: a near miss needs a long name, the same first sound,
    a close length, and no little word (a, the, me...) at either end."""
    toks = _tokens(text)
    out, pos, i = [], 0, 0
    while i < len(toks):
        best = None  # (score, words, canonical, end index)
        for n in range(min(4, len(toks) - i), 0, -1):
            j = i + n - 1
            seps = [text[toks[k][1]:toks[k + 1][0]] for k in range(i, j)]
            if any(not re.fullmatch(r"[\s\-':]{1,3}", s) for s in seps):
                continue
            words = [t[2] for t in toks[i:j + 1]]
            heard = " ".join(words)
            possessive = ""
            if words[-1].lower().endswith("'s"):
                possessive = "'s"
                heard = heard[:-2]
            sq = _squash(heard)
            if not sq or sq.isdigit():
                continue
            canon = index.exact.get(sq)
            score = 1.0
            if canon is None and len(sq) >= (5 if n > 1 else 7) and not all(common(w) for w in words):
                canon = index.sound.get(phonetic(heard))
                score = 0.99
            if canon is None:
                canon, score = _near(heard, sq, words, index)
            if canon is None:
                continue
            # a single word already right but for case: plain-English names keep the speaker's case
            if n == 1 and score == 1.0 and sq in ENGLISH and sq not in index.custom:
                continue
            # only the case differs: names get their capitals, spells stay as said
            if heard.lower() == canon.lower() and _squash(canon) not in index.proper:
                continue
            cand = (score, n, canon + possessive, j)
            if best is None or cand[:2] > best[:2]:
                best = cand
        if best is None:
            i += 1
            continue
        score, n, canon, j = best
        start, end = toks[i][0], toks[j][1]
        if canon.startswith("The ") and text[start:start + 4] == "the ":
            canon = "the " + canon[4:]  # ("in the Barrens", not "in The Barrens")
        if text[start:end] != canon:
            out.append(text[pos:start])
            out.append(canon)
            pos = end
        i = j + 1
    out.append(text[pos:])
    return "".join(out)


def _near(heard, sq, words, index):
    """The best near miss for these heard words, or (None, 0)."""
    if len(sq) < 7:
        return None, 0
    if words[0].lower() in STOP or words[-1].lower() in STOP:
        return None, 0
    # plain English heard: "healing emotion" isn't "Healing Potion", "dial" isn't "Diail"
    if all(common(w) for w in words):
        return None, 0
    ph = phonetic(heard)
    best, best_score = None, 0
    for tsq, tph, term, twords in index.by_letter.get(ph[:1], ()):
        if not (0.85 * len(tsq) <= len(sq) <= 1.2 * len(tsq)) or len(tsq) < 7:
            continue
        if twords > len(words) + 1:  # "Mark of the Wild" isn't one heard word
            continue
        m = difflib.SequenceMatcher(None, sq, tsq)
        if m.real_quick_ratio() < 0.84 or m.quick_ratio() < 0.84:
            continue
        score = max(m.ratio(), _score(ph, tph))
        # same consonants in the same order ("zol gurab" / Zul'Gurub, "orgrimmer" / Orgrimmar)
        if score < 0.9 and len(tsq) >= 7 and m.ratio() >= 0.7 and _skeleton(ph) == _skeleton(tph):
            score = 0.9
        need = 0.9 if len(words) == 1 else 0.86
        if tsq in index.custom:
            need = max(need, 0.9)
        if score >= need and score > best_score:
            best, best_score = term, score
    return best, best_score


def correct(text, custom=(), enabled=True):
    """What the engine heard, with the game's words put right. Plain
    English goes through unchanged."""
    if not enabled or not text:
        return text
    try:
        index = index_for(custom)
        text = _apply_misheard(text)
        text = _letters(text)
        text = _bare_case(text)
        text = _fuzzy(text, index)
        return re.sub(r"\s+", " ", text).strip()
    except Exception:
        return text  # (never lose a line over this)


# ---------------------------------------------------------------- the prompt
# Whisper reads the prompt as what was said just before: short chat-style
# lines, most important first (a smaller budget keeps the first ones).
PROMPT_LINES = [
    "Orgrimmar, Stormwind, Ironforge, Undercity, Thunder Bluff, Darnassus, Elwynn Forest, Westfall.",
    "Zul'Gurub, Onyxia, Ragnaros, Blackwing Lair, Naxxramas, Scholomance, Stratholme, BRD, UBRS.",
    "LFG Deadmines, LFM Molten Core, need a tank and a healer. WTS Runecloth, WTB Black Lotus, PST.",
    "OOM, drinking. Sheep the add, sap the pat, AoE the pack, CC on skull. Wipe, rez and rebuff.",
    "Buffs: Power Word: Fortitude, Mark of the Wild, Arcane Intellect, Blessing of Kings.",
    "Frostbolt, Fireball, Polymorph, Flash Heal, Renew, Rejuvenation, Sunder Armor, Taunt.",
    "Paladin, Shaman, Warlock, Druid, Rogue, Hunter, Priest, Mage, Warrior. Tauren, Night Elf.",
    "Party, raid, guild, say, whisper, cancel. gz, ty, np, omw, brb, afk, inc, gg, lol.",
]
PROMPT_TOKENS = 160   # prompt + hotwords together (Whisper's cap is 223 each, 448 with the answer)
HOTWORD_TOKENS = 60   # of that, the player's own words at most


def estimate_tokens(text):
    """A careful guess at Whisper's token count with no tokenizer to hand
    (game names split into many pieces, so a word is charged by its length)."""
    count = 0
    for word in re.findall(r"[A-Za-z0-9']+|[^\sA-Za-z0-9']", str(text)):
        if word[0].isalnum() or word[0] == "'":
            count += max(1, -(-len(word) // 3)) + 2 * word.count("'") + (1 if len(word) > 1 and word.isupper() else 0)
        else:
            count += 1
    return count + count // 10  # (a tenth spare: never a guess too low)


def build_prompt(custom=(), enabled=True, hotwords_ok=True, count=None, budget=PROMPT_TOKENS):
    """(initial_prompt, hotwords) for Whisper. The player's words come first:
    as hotwords when this faster-whisper takes them, else at the start of
    the prompt. count(text) -> tokens (the real tokenizer when loaded)."""
    count = count or estimate_tokens
    if not enabled:
        return None, None  # (the engine's own short hint, as before WoW words)
    custom = clean_custom(custom)
    hot = None
    used = 0
    mine = ""
    if custom:
        picked = []
        for w in custom:
            trial = ", ".join(picked + [w])
            if count(trial) > HOTWORD_TOKENS:
                break
            picked.append(w)
        if picked:
            mine = ", ".join(picked)
            if hotwords_ok:
                hot = mine
                used = count(hot)
    lines = []
    if mine and not hotwords_ok:
        lines.append(mine + ".")
    for line in PROMPT_LINES:
        trial = " ".join(lines + [line])
        if used + count(trial) > budget:
            break
        lines.append(line)
    return " ".join(lines), hot


def is_prompt_echo(text, prompt, hotwords=None):
    """Whisper on near-silence sometimes "hears" its own prompt back: a line
    of 8+ words found word for word in the prompt is that, not speech."""
    words = re.findall(r"[a-z0-9']+", str(text).lower())
    if len(words) < 8:
        return False
    pool = " " + " ".join(re.findall(r"[a-z0-9']+", (str(prompt or "") + " " + str(hotwords or "")).lower())) + " "
    return (" " + " ".join(words) + " ") in pool


# ------------------------------------------------- other languages (3.10)
# (12-17, mottigejean in #cf-voice: Dutch "hearthstone" came out "hardstone",
# "loot" as "lood") Players say the game's English words inside their own
# language. Two things help: a short prompt for Whisper with those words in a
# line of that language, and a small fix pass - WoW names put back together
# ("iron forge" -> Ironforge), near-misses of long names ("Orgrimar"), and per
# language the mishearings seen on our test lines that are not words of that
# language themselves. Measured 12-17 (Whisper small, all test takes):
# nl 16.1% -> 9.8%, fr 13.2% -> 7.8%, it 8.2% -> 4.7%, pt 11.6% -> 7.9%,
# es 5.6% -> 5.5% (the nl fixes come from those same lines: optimistic there).
OTHER_PROMPT = {
    "nl": "Groep, raid, loot, hearthstone, pull, tank, healer, healen, mobs, spell, rogue, portal, instance, "
          "flight master, quest. Deadmines, Orgrimmar, Stormwind, Ironforge, Darnassus.",
    # (no German prompt: measured 12-17, Whisper small 4.6% -> 5.0% errors with it)
    "sv": "Grupp, raid, loot, hearthstone, pull, tank, healer, heala, mobs, spell, rogue, portal, instance, "
          "flight master, quest. Deadmines, Orgrimmar, Stormwind, Ironforge, Darnassus.",
    "fr": "Groupe, raid, loot, pierre de foyer, pull, tank, heal, mobs, sort, instance, quête. "
          "Orgrimmar, Hurlevent, Forgefer, Darnassus.",
    "es": "Grupo, banda, loot, piedra de hogar, pull, tanque, healer, mobs, hechizo, mazmorra, misión. "
          "Orgrimmar, Ventormenta, Forjaz, Darnassus.",
    "it": "Gruppo, raid, loot, pietra del ritorno, pull, tank, healer, mob, incantesimo, istanza, missione. "
          "Orgrimmar, Roccavento, Forgiardente, Darnassus.",
    "pt": "Grupo, raide, loot, pedra de regresso, pull, tanque, healer, mobs, feitiço, masmorra, missão. "
          "Orgrimmar, Ventobravo, Altaforja, Darnassus.",
}
# languages whose players use the English names (no WoW client of their own):
# only there are near-misses fixed towards the English names
ENGLISH_NAMES_LANGS = {"nl", "sv"}
# mishearings per language (only ones that aren't ordinary words of that language)
OTHER_MISHEARD = {
    "nl": {"hardstone": "hearthstone", "hartsteen": "hearthstone", "hartstone": "hearthstone", "lood": "loot",
           "flightmaster": "flight master", "vleidmaster": "flight master", "deadminds": "Deadmines",
           "dat mines": "Deadmines", "dead mines": "Deadmines", "poll": "pull", "poel": "pull", "pool": "pull",
           "hielen": "healen", "heelen": "healen", "gehield": "gehealed", "instants": "instance",
           "thunder fury": "Thunderfury", "west val": "Westfall", "summen": "summonen", "duïlleren": "duelleren",
           "arken": "Arcane", "arkane": "Arcane"},
    "sv": {"hardstone": "hearthstone", "heartstone": "hearthstone", "heart stone": "hearthstone",
           "flightmaster": "flight master", "deadminds": "Deadmines", "dead mines": "Deadmines",
           "thunder fury": "Thunderfury", "hila": "heala", "årgrimmar": "Orgrimmar", "cool down": "cooldown",
           "somona": "summona", "västfall": "Westfall", "västfal": "Westfall", "intelect": "Intellect",
           "arkan intellekt": "Arcane Intellect", "ragnar oss": "Ragnaros", "lut": "loot", "wipade": "wipeade"},
}


def other_prompt(lang, custom=()):
    """Whisper's prompt for a language other than English (None: no prompt)."""
    base = OTHER_PROMPT.get(lang)
    if not base:
        return None
    own = ", ".join(clean_custom(custom)[:20])
    return base + (" " + own + "." if own else "")


_NAME_INDEX = None


def _names():
    """squashed -> canonical for proper names (places, bosses, people, items)."""
    global _NAME_INDEX
    if _NAME_INDEX is None:
        idx = {}
        for group in (CITIES, ZONES, DUNGEONS, RAIDS, BOSSES, NPCS, LATER, ITEMS):
            for t in group:
                idx.setdefault(_squash(t), t)
        _NAME_INDEX = idx
    return _NAME_INDEX


def correct_other(text, lang, custom=()):
    """The fix pass for a language other than English: the language's own
    mishearings, WoW names joined / split back ("iron forge" -> Ironforge),
    long names one or two letters off ("Orgrimar" -> Orgrimmar), the player's
    own words. Never loses a line."""
    import difflib
    if not text:
        return text
    try:
        for wrong, right in sorted(OTHER_MISHEARD.get(lang, {}).items(), key=lambda kv: -len(kv[0])):
            pat = re.compile(r"(?<![\w'])" + re.escape(wrong) + r"(?![\w'])", re.IGNORECASE | re.UNICODE)
            text = pat.sub(lambda m, r=right: (r[:1].upper() + r[1:]) if m.group(0)[:1].isupper() else r, text)
        names = dict(_names()) if lang in ENGLISH_NAMES_LANGS else {}
        for w in clean_custom(custom):
            names[_squash(w)] = w
        tokens = re.findall(r"\S+", text)
        out, i = [], 0
        while i < len(tokens):
            done = False
            for n in (3, 2, 1):
                if i + n > len(tokens):
                    continue
                chunk = tokens[i:i + n]
                core_words = [re.sub(r"^\W+|\W+$", "", t) for t in chunk]
                sq = _squash("".join(core_words))
                hit = names.get(sq) if len(sq) >= 5 else None
                if hit is None and n == 1 and len(sq) >= 7 and sq.isascii() and names:
                    close = difflib.get_close_matches(sq, list(names), n=1, cutoff=0.86)
                    hit = names[close[0]] if close else None
                if hit is not None and (n > 1 or core_words[0] != hit):
                    lead = re.match(r"^\W*", chunk[0]).group(0)
                    trail = re.search(r"\W*$", chunk[-1]).group(0)
                    out.append(lead + hit + trail)
                    i += n
                    done = True
                    break
            if not done:
                out.append(tokens[i])
                i += 1
        return " ".join(out)
    except Exception:
        return text
