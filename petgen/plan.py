"""What petgen generates for one pet: images, head-sweep clips and action clips.

Prompts are the ones tuned on Chunky, generalised with {pet} / {species}.
Every item has a stable key; results are cached under work/ by that key, so a
re-run never pays for something it already has.
"""

# ---------------------------------------------------------------- images
# (key, refs, prompt). refs name earlier results ('photos' = customer photos).
GREEN_BG = ("Background: perfectly flat, uniform chroma-key green screen (pure green #00B140), evenly lit, "
            "no gradient, no floor line, no shadow. No green tint on the {species}. Use the other reference photos "
            "to keep the markings accurate. No text, no props, no collar. Square image.")

MASTER = ("Photorealistic photo of this exact {species} (use all reference photos: same coat colours and markings, "
          "same eye colour, same ear shape, same body shape and size). Sitting upright on the floor, full body "
          "visible, facing the camera, head straight, looking directly into the lens, mouth closed, calm. Plain "
          "seamless light-grey studio background, soft even studio lighting, sharp focus, the whole {species} in "
          "frame with generous space around it, no collar, no props, no text. Square image.")

# The sitting pose is the start of everything (head tracking, every trick), so it is always FRONT-ON, even when the
# customer's sitting photo is at an angle (an angled sit made the first live order drift into side views).
GREEN_SIT = ("Recreate the first image: the same {species}, sitting perfectly straight like a statue posing for a "
             "portrait, turned to face the camera straight on: chest and face toward the lens, shoulders square to the "
             "camera, both front legs straight and side by side, body symmetrical left to right, head upright, even "
             "if the photo shows it sitting at an angle. Its chest, chin and belly show the same clean fur colour as in the photos, matching its real markings. Same size and position in the frame, same lighting, looking "
             "straight into the lens. Only change "
             "the background: replace the entire background and floor with a perfectly flat, uniform chroma-key green "
             "screen (pure green #00B140), evenly lit, with no gradient, no texture, no floor line and no shadow. Keep "
             "the {species} photorealistic with natural colours (no green tint). Use the other reference photos only to "
             "keep the markings accurate. No text, no props. Square image.")

# EXPERIMENT (owner, Nov 23): girls sitting at a slight angle, so the near legs hide the belly (the owner's Chewie,
# sitting angled, never showed male anatomy). Tested on Charlie's photos: body turned, head to the camera, belly hidden.
# Used only by test orders with order.json experiment.sit = 'angled' until head tracking from it has been judged.
GREEN_SIT_ANGLED = ("Recreate the first image: the same {species}, sitting calmly and upright in a gentle three-quarter "
                    "front view: its body is turned only about 20 degrees to its right, so its chest still faces mostly "
                    "toward the camera, both shoulders and both front legs are clearly visible, and only a little of one "
                    "side of its body shows. It is much closer to facing the camera than to a side profile. Its head faces "
                    "the camera and it looks straight into the lens. Its near front leg stands straight in front of its "
                    "chest and belly, and its hind legs are tucked neatly beside its body, like a dog sitting for a "
                    "portrait at a slight angle. Same size and position in the frame, same lighting. Only change the "
                    "background: replace the entire background and floor with a perfectly flat, uniform chroma-key green "
                    "screen (pure green #00B140), evenly lit, with no gradient, no texture, no floor line and no shadow. "
                    "Keep the {species} photorealistic with natural colours (no green tint). Use the other reference "
                    "photos only to keep the markings accurate. No text, no props. Square image.")

# Angled sits must stay a gentle three-quarter view like Charlie's (Nov 23): Baja's came out almost side-on and then her
# head could only turn one way. media.sit_turn measures it (the vision model called both 45 degrees): Charlie 0.17,
# Baja 0.30, front-on 0.02.
SIT_TURN_RANGE = (0.08, 0.23)

GREEN_LIE = ("Same {species} as in the first image, photorealistic, same camera position, same distance and framing, "
             "same lighting. It is now lying down on its belly in a relaxed sphinx pose, front legs stretched forward, "
             "head up, awake, looking straight into the camera, mouth closed, whole body inside the frame, centred. " + GREEN_BG)

# Which way the pet lies (order.json lie_side, owner's choice per pet, Dec 26): 'right' = head and front legs on the left
# of the picture, body and rear toward the right, like Chewie. Peaches sits angled with her body toward the right, but
# lay down turning the other way (rear left), so every lie / sleep / get-up video had to turn her right round.
SIDE_WORDS = {'right': ('left', 'right'), 'left': ('right', 'left')}
LIE_SIDE_IMAGE = (" It lies at a three-quarter angle: its head and front legs are on the {head} side of the picture and its "
                  "body and back legs stretch toward the {rear} side, chest and face toward the camera.")
LIE_SIDE_VIDEO = (" As it lies down its rear settles toward the {rear} side of the picture, the same side its body already "
                  "angles toward while sitting, with its head and front legs on the {head} side, chest and face toward the camera.")
LIE_SIDE_SLEEP = " It stays lying the same way, head on the {head} side of the picture and body toward the {rear} side."


def lie_side_note(template, side):
    head, rear = SIDE_WORDS[side]
    return template.replace('{head}', head).replace('{rear}', rear)


# The sleeping pose is an EDIT of the pet's actual lying frame (end of lie_down), so it
# keeps the same scale and spot (measuring head size across poses is unreliable: ears fold).
SLEEP_EDIT = ("Edit this photo. Keep the same {species} with the same markings, in exactly the same spot, at exactly "
              "the same size and scale, same camera position and framing, same lighting and the same flat chroma-key "
              "green background. Only change its pose: it is now fast asleep, still lying on its belly in the same "
              "place, chin resting on its front paws, eyes fully closed, ears relaxed, peaceful. Photorealistic. "
              "Square image, same size.")

H_DIR = {0: "far toward the LEFT side of the image (head turned about 40 degrees to the image's left)",
         2: "straight ahead at the camera",
         4: "far toward the RIGHT side of the image (head turned about 40 degrees to the image's right)"}
V_DIR = {'up': "and clearly upward (chin raised about 30 degrees, nose pointing up, eyes looking up toward the top of the image)",
         'hu': "and upward (chin raised about 15 degrees, eyes looking up)",
         'level': "at eye level",
         'hd': "and slightly downward (head lowered about 12 degrees, eyes looking a little down)",
         'down': "and downward (head lowered about 25 degrees, eyes looking down at the floor in front of it)"}
# what a vision check must see in each head height (centre pose); used to retry weak poses
V_OK = {'up': {'up'}, 'hu': {'up', 'slightly up'}, 'hd': {'slightly down', 'down'}, 'down': {'down', 'slightly down'}}
GAZE = ("Edit this photo. Keep EVERYTHING identical: the same {species} with the same markings, the same body position, "
        "paws, framing, scale, lighting and the flat chroma-key green background. Do not move or change the body at all. "
        "Only change where it is looking: turn its head and eyes so it looks {h} {v}. Its eyes clearly look that way "
        "too (pupils turned in that direction, not back at the camera), and its nose points there, like a pet following "
        "something with its gaze. Mouth closed. Photorealistic. Square image, same size.")

# Tail: customers say whether their pet has one (many French Bulldogs, Corgis, Aussies... don't).
# Every prompt gets the matching note so the models never invent a tail.
TAILS = {
    'yes': {'note': '', 'and': ' and tail', 'raised': ' with its tail raised'},
    'stub': {'note': ' This {species} has only a very short stubby tail: never show a long tail.', 'and': '', 'raised': ''},
    'none': {'note': ' This {species} has no tail at all (bobtail / docked): never draw or show a tail.', 'and': '', 'raised': ''},
}
# Sex: customers say male / female. Unprompted, the models give every pet male anatomy, so female
# pets get a note in every prompt (and a vision check on images and clips).
SEX_NOTE = {'female': ' This {species} is female: anatomically a female, with no male genitals (no penis or sheath on the belly).',
            'male': ''}
# Video models follow positive descriptions better than "no X": used for a female pet's later tries
# of a clip whose earlier tries still showed male anatomy (Chewie's eat / bark, 3 tries each).
SEX_NOTE_STRONG = {'female': ' She is a female {species}: between her hind legs her belly is smooth, plain and soft, '
                             'exactly like in the first frame, all the way through the clip.', 'male': ''}
# Image model: words like "genitals / penis / sheath" make it pixelate that area (a mosaic censor block on
# Tess's and Chewie's sitting images, Nov 19), so images get a plain description of a female body instead.
SEX_NOTE_IMAGE = {'female': ' She is a female {species}: her chest, belly and the area between her hind legs are covered '
                            'in the same smooth, natural fur as the rest of her body.', 'male': ''}
SEX_EXTRA_TRIES = 1
# tricks where the pet stays seated: female pets get the clean belly of the sitting pose patched in
# (media.patch_groin); the video model adds male anatomy mid-clip whatever the prompt says
SEATED_TRICKS = {'eat', 'bark', 'puppy', 'wag'}
# female pets: front-on standing / squatting tricks get a dark shadow between the legs (media.shade_belly)
SHADE_TRICKS = set()   # (was {'poop'}: Seedance 2.5 draws girls correctly, and the shadow read as a dark blob)
# of those, the vision check's 'male anatomy' is ignored only where it misreads the front-on shadow (play bow);
# poop keeps the check: if it still shows, it's retried once and then flagged so the owner can drop it
SHADE_NO_SEX_CHECK = set()
# lying / sleeping: female pets get a clean edit of each resting pose (FEMALE_EDIT), patched into the
# frames of these clips wherever the pet is in that pose
# tricks where the pet stands / moves: female pets get KEYFRAME_EDITS frames image-edited to a clean
# female belly, and every frame is patched from the nearest edited frame (media.patch_from)
MOVING_TRICKS = {}   # tried {'stand': 5, 'poop': 6, 'wag': 4}: too much motion to match frames; poses changed instead
# Female pets: versions of tricks that keep the belly out of view (the video model adds male anatomy
# whenever it's visible, i.e. in side views; front-facing views hide it). Same clip names.
# Vision check on the sitting pose (everything else starts from it): straight-on, symmetric, no glitches.
SIT_CHECK = ('Look at this photo of a {species} on a green background. Answer only JSON: {"front_on": true|false, '
             '"artifacts": true|false}. "front_on" = it sits straight facing the camera (chest toward the camera, '
             'shoulders square, both front legs side by side, body roughly symmetric left/right), not turned to one '
             'side or at a three-quarter angle. "artifacts" = the image has a glitch: a dark rectangle or block, a '
             'smudge, a hole, or a patch of the green background colour ON the animal (chest, chin, belly). Natural '
             'markings are NOT glitches: white or pale chest patches, blazes, merle spots, brindle stripes, darker '
             'muzzles or ears, and a slight green reflection on pale fur are all fine.')

# Retries learn from the failed try: each problem the QA found adds a fix to the next try's prompt.
RETRY_HINTS = [
    (('side profile',),
     " The body is turned only slightly, a gentle three-quarter front view: the chest faces the camera and both front legs are fully visible, far less side-on than a profile."),
    (('not turned at an angle',),
     " The body is clearly turned about 20 degrees to its right, so one front leg stands slightly in front of the chest and belly."),
    (('cut off', 'frame edge', 'paws cut off'),
     " The camera is further back: the whole {species}, from the tips of its ears to its paws, stays well inside the frame with empty space on every side, even at its tallest or most stretched moment."),
    (('pushes in', 'zoom', 'grows'),
     " The camera is locked off on a tripod: no zoom, no push-in, no camera movement. The {species} stays exactly the same size in the frame for the whole clip."),
    (('does not end', 'expected pose', 'end in'),
     " It must end in exactly the same pose, position and size in the frame as the final frame image."),
    (('male anatomy',),
     " The {species} is a girl: female body, smooth belly between the back legs, nothing hanging below the belly."),
    (('not sitting straight', 'turned'),
     " It sits perfectly straight and symmetrical, square to the camera, like a statue: not turned to either side."),
    (('glitch', 'dark patch'),
     " Its chest, chin and belly show the same clean, natural fur colour as in the reference photos."),
    # (positive wording only: naming "dark patches / blocks / smudges" made the image model paint them on the chest,
    #  Chunky's order Nov 20: all 3 sitting images had a dark blotch; the same lesson as SEX_NOTE_IMAGE)
    (('tail',),
     " Keep the {species}'s rear in view without any tail."),
]


def retry_hint(problems):
    text = ' '.join(problems or []).lower()
    return ''.join(h for keys, h in RETRY_HINTS if any(k in text for k in keys))


# Cats: cat versions of the dog-only tricks (a cat doesn't bark or pant) and their menu names
CAT_ACTIONS = {
    'bark': "The {species} meows at the camera two times, like a cat talking: each meow it opens its mouth showing its small teeth and pink tongue, its whiskers move, then it closes its mouth and returns to exactly the same calm sitting pose as the start, looking at the camera. It is a cat meowing, never barking or panting.",
    'wag': "The {species} is happy and content while staying firmly seated the whole time: it purrs, squeezes its eyes into slow happy blinks, rubs its cheek against the air and kneads its front paws on the floor a few times, then settles back into exactly the same calm sitting pose as the start, looking at the camera. It is a cat, so it never pants or sticks its tongue out.",
    'puppy': "The {species} looks up at the camera with big round pleading eyes, pupils wide, tilting its head slightly to one side as if asking for a treat, then returns to exactly the same calm sitting pose as the start, looking at the camera.",
}
CAT_LABELS = {'bark': 'Meow', 'wag': 'Happy purr', 'puppy': 'Kitten eyes'}

# menu names that differ from the default for female pets (the app and preview read manifest['labels'])
# Girls' Stand (pipeline.action, since Nov 23 for every girl dog): a play bow facing the camera hides the belly. The
# menu then says "Play bow". (It was the fallback after the hind-legs Stand showed male anatomy on every try.)
FEMALE_STAND_FALLBACK = ("The {species} gets up from sitting and does a big happy play bow facing the camera: it lowers its chest "
                         "and front legs to the floor with its rear end raised behind it, stretching and looking playfully at the "
                         "camera, then straightens up and sits back down in exactly the same calm sitting pose as the start, "
                         "looking at the camera. The camera is further back and stays still: the whole {species}, from its ears to "
                         "its front paws and chin, stays well inside the frame with empty space below it, even at the lowest "
                         "point of the bow.")   # (Baja's first bows ran off the bottom in 56-69% of frames)
FEMALE_LABELS = {}   # (was {'stand': 'Bow'} while girls did a play bow; Seedance 2.5 stands them up properly)

FEMALE_ACTIONS = {
    # like Chunky's poop, but at a three-quarter angle (side-on showed male anatomy) and low to the floor
    'poop': "The {species} gets up from sitting onto all four paws (it never rises onto its hind legs), standing facing the camera with its body turned only slightly, chest and face toward the camera and its rear behind it, like a happy dog standing in front of the camera. Then it bends its back legs and lowers its rear toward the floor into a squat as if pooping, still facing the camera so its chest and front legs hide its belly, the way a female {species} squats, and holds the squat for about two seconds in the middle of the clip, then rises back onto all four paws and stands for a moment, then sits down again in exactly the same pose as the start, looking at the camera.",
    'get_up': "The {species} gets up from lying down by turning toward the camera as it rises, ending sitting upright and facing the camera, looking straight at the camera.",
    'wag': "The {species} gets excited and happy while staying firmly seated on its bottom the whole time (it never stands up): it wiggles its shoulders and whole body side to side, opens its mouth into a happy pant with its tongue out, ears perk, then closes its mouth and settles back into exactly the same calm sitting pose as the start, looking at the camera.",
}
# Girls sit at a gentle angle (owner, Nov 23). Clips that end sitting must end in THAT pose: Baja's wake_up ended
# front-on (and the video model ignores last_image for subtle pose differences), a visible jump back to her angled sit.
ANGLED_SIT_END = (" It ends in exactly the sitting pose of the last image: sitting upright with its body turned slightly "
                  "to its right, a gentle three-quarter view with its near front leg in front of its chest and belly, "
                  "head facing the camera.")
# Seedance 2.5's wake_up stretched Baja's back legs past the frame edge (Nov 24, both tries): a small stretch, camera back.
ANGLED_WAKE_STRETCH = (" Its stretch is small and compact: it pushes its front paws forward a little while its back legs stay "
                       "tucked under its body. The camera is further back and stays still, so the whole {species}, from its "
                       "ears to the tips of its paws, stays well inside the frame with empty space on every side the whole time.")
ANGLED_ENDS = {'wake_up': ANGLED_WAKE_STRETCH + ANGLED_SIT_END, 'get_up': ANGLED_SIT_END}
# every pet's wake_up gets the small, camera-further-back stretch (Tucker, Dec 18: his front paw left the frame on
# the left in 35% of frames; until then only angled girls had this wording)
WAKE_STRETCH = ANGLED_WAKE_STRETCH
# sleep clips are pinned to the sleeping still (seconds of crossfade at the start, at the end): the loop's first and
# last frames are exactly the same picture, and falling asleep / waking up meet it there (owner, Dec 18)
PIN_TO_STILL = {'sleep_loop': (0.5, 1.0), 'fall_asleep': (0.0, 0.5), 'wake_up': (0.5, 0.0)}
REST_CLIPS = {'lie_down', 'get_up', 'fall_asleep', 'sleep_loop', 'wake_up'}
FEMALE_EDIT = ("Edit this photo. Keep EVERYTHING identical: the same {species}, same pose, same position, same size "
               "and scale, same lighting, same flat chroma-key green background. Change only one small detail: "
               "this {species} is female, so the belly between its hind legs is smooth and plain, like a female's. "
               "Photorealistic. Square image, same size.")   # one more try for clips that fail only the female-anatomy check
# Video model: keep the whole pet in shot (a cut-off pet can't be fixed afterwards)
IN_FRAME = ' The whole {species} stays fully inside the frame at all times, with space around it; the camera does not zoom or move.'

# head heights for head tracking, top to bottom. Owner, Nov 25 (after comparing Bella's 3 / 4 / 5 heights side by side):
# new pets get 4 heights (13 head-turn videos, ~$5.90 instead of ~$8). 'slightly down' is the one dropped: the pet sits
# in the bottom-right corner, so the mouse is almost always above or level with its head. Pets made with 5 keep 5.
ROWS = ['up', 'hu', 'level', 'down']
ROWS_FULL = ['up', 'hu', 'level', 'hd', 'down']
ROWS_LITE = ['up', 'level', 'down']
ROW_V = {'up': 0, 'hu': 0.5, 'level': 1, 'hd': 1.5, 'down': 2}   # each height on the player's 0 (up) .. 2 (down) scale
HEAD_ROWS = {'4': ROWS, '5': ROWS_FULL, '3': ROWS_LITE}   # order.json head_rows -> heights


def image_items():
    items = [
        ('master', ['photos'], MASTER),
        ('green_sit', ['master', 'photos'], GREEN_SIT),
        ('green_lie', ['master', 'photos'], GREEN_LIE),
    ]
    return items


def gaze_item(col, row):
    """Head-direction edit of the normalised sitting keyframe (sweep end points / centres)."""
    return (f'gaze_{col}_{row}', ['kf_sit'], GAZE.replace('{h}', H_DIR[col]).replace('{v}', V_DIR[row]))


# ---------------------------------------------------------------- clips
SWEEP = ("The {species} stays seated with its body, chest, legs and ear position completely still. It slowly and "
         "smoothly turns only its head {path}, at a perfectly steady, even speed across the whole clip, its eyes "
         "leading the turn in the same direction, mouth closed, no blinking, no other movement. Throughout, including "
         "as it passes the middle, its head stays {tilt}; it never returns to a level head.")
TILT = {'up': "clearly tilted upward, chin raised, eyes looking up", 'hu': "tilted upward, eyes looking above eye level",
        'level': "level, looking at eye level", 'hd': "slightly lowered, eyes looking a little below eye level",
        'down': "clearly lowered, eyes looking down at the floor"}
PATH = {(0, 4): "from looking far toward the left side of the image to looking far toward the right side of the image",
        (0, 2): "from looking far toward the left side of the image to looking straight at the camera",
        (2, 4): "from looking straight at the camera to looking far toward the right side of the image",
        (2, 0): "from looking straight at the camera to looking far toward the left side of the image",
        (4, 2): "from looking far toward the right side of the image to looking straight at the camera"}


def sweep_item(row, c0=0, c1=4):
    first = 'kf_sit' if (c0 == 2 and row == 'level') else f'kf_gaze_{c0}_{row}'
    last = 'kf_sit' if (c1 == 2 and row == 'level') else f'kf_gaze_{c1}_{row}'
    return {'key': f'sweep_{row}_{c0}{c1}', 'first': first, 'last': last, 'seconds': 5,
            'prompt': SWEEP.replace('{path}', PATH[(c0, c1)]).replace('{tilt}', TILT[row])}


# Actions: key -> (first keyframe, last keyframe, seconds, prompt, convert options)
ACTIONS = {
    'wag': ('kf_sit', 'kf_sit', 5, "The {species} gets excited and happy: it wiggles its whole rear end{tail_and} side to side while staying seated, opens its mouth into a happy pant with its tongue out, ears perk, then closes its mouth and settles back into exactly the same calm sitting pose as the start, looking at the camera.", {}),
    'puppy': ('kf_sit', 'kf_sit', 5, "The {species} gives sweet puppy-dog eyes: it slowly lowers and tilts its head to one side, looks up at the camera with big soulful pleading eyes, ears slightly back, then slowly straightens its head and returns to exactly the same sitting pose as the start.", {}),
    'stand': ('kf_sit', 'kf_sit', 7, "The {species} stands up on its hind legs, like it is begging: it rises from sitting onto its back legs with its front paws raised in front of its chest, balancing upright for a moment while looking at the camera, then lowers itself and sits back down in exactly the same calm sitting pose as the start, looking at the camera.", {'wide': True}),
    'eat': ('kf_sit', 'kf_sit', 4, "The {species} has just been given a treat: it happily chews with its mouth, jaw moving up and down, swallows, then licks its lips and nose with its tongue a couple of times, looking pleased, then closes its mouth and returns to exactly the same calm sitting pose as the start, looking at the camera.", {}),
    'bark': ('kf_sit', 'kf_sit', 4, "The {species} barks loudly at the camera two times: each bark it opens its mouth wide showing teeth and tongue, its head jerks slightly forward, cheeks puff, then it closes its mouth and returns to exactly the same calm sitting pose as the start.", {}),
    'poop': ('kf_sit', 'kf_sit', 8, "The {species} stands up, turns its body sideways, hunches its back into a squat{tail_raised} as if pooping, holds briefly, then stands, turns back toward the camera and sits down again in exactly the same pose as the start.", {}),
    'lie_down': ('kf_sit', 'kf_lie', 5, "The {species} lies down: from sitting it lowers itself onto its belly, turning its body only partly as it goes down, ending lying at a three-quarter angle to the camera (body angled about 45 degrees, chest and face toward the camera, rear further back) with its back legs tucked to one side, front legs resting on the floor in front of its chest, head up looking at the camera, exactly matching the final frame. Its paws never reach toward the camera; all four paws stay fully inside the frame.", {'spread': True, 'derive': 'lie', 'low': True}),
    # 'lie' / 'sleep' are taken from the LAST FRAME of lie_down / fall_asleep ('derive'), so clips connect exactly
    # (an image-generated pose never quite matches where a video ends). 'sleep' is an
    # image edit of that lying frame (SLEEP_EDIT), made before fall_asleep runs.
    'get_up': ('kf_lie_end', 'kf_sit', 4, "The {species} gets up from lying down and sits upright, ending sitting and looking straight at the camera.", {'spread': True, 'low': True}),
    'fall_asleep': ('kf_lie_end', 'kf_sleep_end', 6, "The {species} gets sleepy: it yawns, its eyelids get heavy, it lowers its head and rests its chin on its front paws, and closes its eyes, falling asleep in the same spot and at the same angle to the camera, ending exactly like the final frame. Its paws stay fully inside the frame.", {'spread': True, 'sleep_edit': True, 'derive': 'sleep', 'low': True}),
    # starts and ends on the (resized) sleeping pose so it loops seamlessly
    'sleep_loop': ('kf_sleep_end', 'kf_sleep_end', 6, "The {species} is fast asleep lying down with its head resting on its paws and eyes closed: its body rises and falls slowly as it breathes deeply, one ear twitches gently once, otherwise completely still. Static camera.", {'ramp': 0.6}),
    'wake_up': ('kf_sleep_end', 'kf_sit', 5, "The sleeping {species} wakes up: it opens its eyes, lifts its head, stretches its front legs, then gets up and sits upright, turning to face the camera, ending sitting and looking straight at the camera.", {'spread': True, 'low': True}),
}
# still each clip should end on (for the end-pose check); derived clips define their own
ACTION_END_STILL = {'lie_down': None, 'get_up': 'sit', 'fall_asleep': 'sleep', 'sleep_loop': 'sleep', 'wake_up': 'sit'}
# clips that need another clip to finish first (they start from its last frame)
DEPENDS = {'get_up': 'lie_down', 'fall_asleep': 'lie_down', 'sleep_loop': 'fall_asleep', 'wake_up': 'fall_asleep'}
# No camera zoom: the pet keeps its size. Tricks where it stays seated may barely change size;
# standing up / lying down / getting up legitimately change it a little (Chunky's poop: 1.26x).
MAX_ZOOM = {'puppy': 1.12, 'bark': 1.12, 'eat': 1.12, 'wag': 1.15, 'sleep_loop': 1.08, 'fall_asleep': 1.15}
MAX_ZOOM_DEFAULT = 1.35
# share of frames the pet may touch a side/top edge (a big wake-up stretch brushes it for a moment)
MAX_EDGE = {'wake_up': 0.06}
# share of frames the paws may run off the bottom (the wake-up stretch reaches toward the camera; Chunky's: 26%)
MAX_BOTTOM = {'wake_up': 0.3}
# ...and for tricks where the pet keeps its shape, how much bigger than at the start it may get
# (catches a slow push-in, e.g. Chewie's yawn-to-sleep grew 1.18x; Chunky's: 1.01x)
# (seated tricks: 1.08 failed tiny, barely visible push-ins on a live order and every retry costs ~$0.40)
MAX_GROWTH = {'fall_asleep': 1.08, 'sleep_loop': 1.05, 'puppy': 1.12, 'bark': 1.12, 'eat': 1.12, 'wag': 1.2}
# Poop removed Nov 20 (owner's call: cost, $0.64 boys / $1.60 girls, and not core). Its prompts stay in ACTIONS /
# FEMALE_ACTIONS so it can be brought back by adding it here.
# Approve page "Send back for a re-make": box -> generated items it makes again (prefix match on the item key).
# The sitting pose is the start of everything, so redoing it remakes the whole pet.
REDO_PARTS = {
    'sit': ('green_sit', 'female_sit'), 'head': ('sweep_', 'gaze_'), 'lie': ('green_lie', 'female_lie', 'lie_down', 'lie_sleep', 'sleep_target'),
    'sleep': ('fall_asleep', 'sleep_loop', 'female_sleep', 'sleep_edit'), 'wake_up': ('wake_up',), 'get_up': ('get_up',),
    'stand': ('stand',), 'wag': ('wag',), 'puppy': ('puppy',), 'eat': ('eat',), 'bark': ('bark',),
}
DEFAULT_ACTIONS = ['wag', 'puppy', 'stand', 'eat', 'bark', 'lie_down', 'get_up', 'fall_asleep', 'sleep_loop', 'wake_up']
# Every pet must ship with everything Chunky has (checked at packaging; missing = Needs review)
REQUIRED_CLIPS = list(DEFAULT_ACTIONS)            # 10 animations (eat powers Feed mode)
REQUIRED_STILLS = ['sit', 'lie', 'sleep']
REQUIRED_ROWS = 4                                  # head-tracking heights (older pets have 5)
FEATURES = ['head tracking (follows the mouse, 33 positions)', 'feed mode (treat tray, drag to feed, eat + wiggle)',
            'naps when the mouse is still', 'gets up after lying down', 'bark only on request']

# rough GPTProto prices (USD) for the cost estimate in the report
PRICE_IMAGE = 0.0804
PRICE_VIDEO_PER_SECOND = 0.08
# Female pets: clips that show the belly are made with Seedance 2.5 (GPTProto dreamina-seedance-2-5), which
# draws female anatomy correctly even standing on the hind legs (tested on Chewie, Nov 2026); 2.0 Mini
# draws male parts whatever the prompt says. About 3-5x the price, so only these clips use it.
# lie_down + get_up added Nov 19: 2.0 Mini drew male parts on Chewie lying down (her lie pose is lie_down's
# last frame) and standing side-on while getting up; patches can't follow that much movement (~+$1.25 per girl)
HQ_CLIPS_FEMALE = {'lie_down', 'get_up', 'lie_sleep'}   # (+ 'poop' while it was made)
# 'stand' left Nov 29 (owner): girl dogs always do the play bow now, which faces the camera with the belly hidden, so
# it's tried on 2.0 Mini (~$0.56/try vs $1.40). Pets whose bow was already made with 2.5 keep it (HQ_BEFORE).
HQ_BEFORE = {'stand'}
# angled girls: 2.0 Mini ignored the angled end pose for wake_up (Baja, Nov 24: 2 tries, both ended front-on with an
# invented white chest patch); 2.5 landed get_up in it. ~$0.80/try vs $0.40.
HQ_CLIPS_ANGLED = {'wake_up'}
PRICE_HQ_VIDEO_PER_SECOND = 0.2    # estimate (720p 1:1; GPTProto lists 480p at ~$0.10/s)


def est_cost(cost):
    return (cost['images'] * PRICE_IMAGE + cost['video_seconds'] * PRICE_VIDEO_PER_SECOND
            + cost.get('video_seconds_hq', 0) * PRICE_HQ_VIDEO_PER_SECOND)

# "Sleep in one go" (owner, Dec 25, trying it on Peaches first: order.json sleep_style = 'one_go'). ONE video goes from
# sitting, through lying down, to asleep, ending on SLEEP_EDIT of the green lying image (kf_sleep_target). It is cut in
# two where the pet rests lying (media.one_go_split): the first part is lie_down, the rest fall_asleep, so the player
# (and the customer's installed app, unchanged) plays Lie down -> Fall asleep as one unbroken movement. The lying pose is
# taken from the cut frame, the sleeping pose from the last frame; get_up / sleep_loop / wake_up start from them.
ONE_GO_SECONDS = 10
ONE_GO_PROMPT_V1 = ("The {species} lies down and falls asleep in one smooth, continuous movement. From sitting it lowers itself "
                 "onto its belly, turning its body only partly as it goes down, and settles lying at a three-quarter angle "
                 "to the camera (chest and face toward the camera, rear further back) with its back legs tucked to one side "
                 "and its front legs resting on the floor in front of its chest. It rests there calmly for a moment with its "
                 "head up, looking at the camera. Then it gets sleepy: it yawns, its eyelids get heavy, it lowers its head, "
                 "rests its chin on its front paws and closes its eyes, falling asleep in the same spot and at the same "
                 "angle, ending exactly like the final frame. All four paws stay fully inside the frame the whole time.")

# v2 (Dec 26): v1's Peaches yawned but kept her head up (never really asleep). Shorter rest, explicit sleeping end.
ONE_GO_PROMPT = ("The {species} lies down and falls asleep in one smooth, continuous movement. From sitting it lowers itself "
                 "onto its belly, turning its body only partly as it goes down, and settles lying at a three-quarter angle "
                 "to the camera (chest and face toward the camera, rear further back) with its back legs tucked to one side "
                 "and its front legs resting on the floor in front of its chest. Straight away it gets sleepy: it yawns, its "
                 "eyelids droop, and it slowly lowers its head all the way down until its chin rests flat on its front paws, "
                 "then closes its eyes fully and sleeps deeply. For the last two seconds it lies completely still, fast "
                 "asleep with its head down on its paws, exactly like the final frame. All four paws stay fully inside the "
                 "frame the whole time.")
# pets without Lie down (manifest noLie): waking goes straight from lying into a sit, so the pet never stands on all
# fours (Peaches's wake-up stood up, her head left the top of the frame and her belly showed)
NO_STAND_WAKE = (" It stays low the whole time: after a small stretch of its front legs forward along the floor, it pushes up "
                 "on its front legs straight into a sitting position, its back legs staying tucked underneath; it never "
                 "stands up on all four legs. The camera is far enough back that the whole {species} stays inside the frame.")
