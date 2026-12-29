# -*- coding: utf-8 -*-
"""Ready prompts for the category pictures of the site (Flow / any image model). One prompt per kind of piece, the same
model and the same look every time, so the staff only changes the model's clothes or character and copies the prompt again.
The prompts are written in English because the image models follow English best; the bot around them speaks Arabic."""

# key, Arabic name, shown in the site's category tiles (the glove is only a prompt)
KINDS = [("necklaces", "العقود", True), ("sets", "الأطقم", True), ("earrings", "الحلق", True), ("rings", "الخواتم", True),
         ("bracelets", "الأساور", True), ("chains", "السلاسل", True), ("belts", "الأحزمة", True), ("bars", "السبائك", True), ("gloves", "الكفوف", False)]
NAME = {k: n for k, n, _ in KINDS}
SITE_KEYS = [k for k, _, s in KINDS if s]

_HEAD = ("Square 1:1 luxury jewelry category photograph, photorealistic editorial jewelry photography. Two attached "
         "references: (1) the MODEL image: keep her exactly as in it, same black dress and dark brown hijab, nothing changed; (2) the PIECE "
         "photo: the jewelry to show.")

_LOCK = ("SHAPE LOCK, THE MOST IMPORTANT RULE: the jewelry is NOT redesigned, it is the exact piece from the photo placed on the model. "
         "Keep the overall silhouette and outline identical: the same width-to-height ratio, the same layout, the same number of rows, "
         "tiers, sections and drops, the same top and bottom edge shape, the same symmetry. The piece keeps its real size: neither "
         "longer, wider, bigger nor smaller than in the photo relative to the body. Do not reinterpret it as another style of jewelry. If "
         "the photo shows it flat, only drape it naturally; the shape stays the same. Before finishing, compare the silhouette with the "
         "photo and correct any difference.")

_FIDELITY = ("DETAILS, EXACT COPY: every link, bead, plate, stone, engraving, cut-out and edge, the pendant and every tassel or drop, the "
             "surface texture (polished, matte, granulated), the clasp, the thickness. Do not simplify, smooth, repeat, add, remove or "
             "invent anything. Same warm yellow gold as the photo, true colour, real reflections. Razor sharp, never hidden by hair, "
             "fabric or fingers. If unsure, copy from the photo, never guess.")

_FRAME = ("FRAMING: a tight crop; her dress and hijab are closed and cover her fully, no bare neck, no chest, no skin except what the piece "
          "needs. Her face is cropped out; where the shot says so only the jawline up to the ear edge shows, never eyes, nose or mouth.")

_WORN = ("WORN NATURALLY: the piece hangs or lies by its own weight and keeps its natural size, shape and length. Hands only touch it lightly "
         "for show; they never hold, pull, lift, stretch or bend it. ONLY the piece in the photo is worn: never add a chain, cord or "
         "link between pieces, never connect an earring to anything, never add any other jewelry.")

_CLEAR = ("NOTHING COVERS THE PIECE: the hijab, its ends, the sleeves, the dress, hair and fingers stay away from the jewelry. No fabric "
          "passes over it, no shadow darkens it. The hijab is pinned tight to the body with firm edges, no loose end. The whole piece is "
          "visible edge to edge.")

_SQUARE = ("OUTPUT FORMAT, STRICT: a perfectly SQUARE image, aspect ratio 1:1 (for example 1024x1024), composed for a square canvas, "
           "whatever the shape of the reference images. Not portrait, not vertical, not landscape.")

_STYLE = ("LIGHT AND COLOUR (the site's palette): deep warm black-brown studio background, almost black; the black dress and dark brown "
          "hijab melt into it; one large soft key light from the side-front making the gold glow with rich highlights, a thin warm rim "
          "light, deep quiet shadows. Luxurious gold-and-black campaign look, real fabric and skin texture.")

_NEG = ("NEGATIVE: no text, no watermark, no logo, no visible face, no eyes, no bare neck, no bare chest, no extra jewelry, no changed, "
        "reshaped, stretched or invented jewelry design, no melted details, no extra fingers, no bright background, no vertical or "
        "rectangular image, no hijab or sleeve over the jewelry.")

_END = ("FINAL CHECK: the jewelry in the result has exactly the same overall shape, proportions and layout as the piece photo, worn naturally on the model.")

# the shot of each kind of piece (the model, her dress and her hijab come from the model image)
_SHOT = {
    "necklaces": "SHOT AND POSE: the crop starts at her jawline (the line of the jaw up to the ear edge shows, nothing above it) and ends at the chest, "
                 "the closed black dress under the hijab. The necklace is worn naturally on the neckline and chest exactly as it lies in real "
                 "life. With one hand only, from the left side, she touches the side of the necklace very lightly with the fingertips, "
                 "relaxed, the head turned slightly so the jawline is displayed. The necklace is centred, symmetrical, "
                 "fully visible down to the lowest pendant or tassel.",
    "sets": "SHOT AND POSE: upper-body crop from the jawline (the jaw line up to the ear shows, nothing above it) down to the waist, a graceful slight "
            "three-quarter turn of the shoulders. One hand touches the edge of the necklace very lightly from the left side, without holding "
            "or moving it. The whole set is worn naturally and visible exactly as in the photo: the necklace on the chest and each earring "
            "on its ear, separate from each other, never joined by any chain, and the bracelet or ring only if the set has them.",
    "earrings": "SHOT AND POSE: tight three-quarter side view from the jawline up to the ear (the jaw line and the ear show, no eyes), the model turns her head "
                "softly away from the camera and lifts her chin a little, one hand lightly touching the hijab edge near the ear without "
                "touching the earring. The earring hangs freely by its own weight from the earlobe in the centre-right of the frame, "
                "exactly as in the photo. The earring is alone: no chain, no necklace, no cord attached to it or hanging from it. The "
                "hijab is tight around the ear, leaving the earlobe clear.",
    "rings": "SHOT AND POSE: close-up of one elegant hand raised in front of the black dress at chest height, the back of the hand toward the "
             "camera, the ring finger slightly extended and the other fingers softly curled, the wrist turned a little as if admiring the "
             "ring. The ring is in the exact centre of the frame; the black fabric is blurred behind.",
    "bracelets": "SHOT AND POSE: close-up of a forearm and wrist lifted in front of the chest, the other hand lightly adjusting the bracelet from the "
                 "side without covering it, a closed black sleeve ending just above the wrist. The bracelet on the wrist is sharp in the "
                 "exact centre of the frame, the dress blurred behind.",
    "chains": "SHOT AND POSE: the crop starts at her jawline (jaw line up to the ear edge, nothing above) and ends at the chest, the closed black dress "
              "under the hijab. The chain is worn naturally and lies on the dress as in real life, every link visible and sharp, the pendant "
              "(if any) hanging in the exact centre. One hand touches the chain very lightly from the left side without lifting or pulling "
              "it, the head turned slightly so the jawline shows.",
    "belts": "SHOT AND POSE: waist-level crop from under the chest to the hips on the closed black dress, the model standing in an elegant "
             "poised stance with one hand resting lightly on the hip beside the belt (never on it) and the other hand relaxed at her side, "
             "the belt at the waist, centred, its full width and every detail sharp.",
    "gloves": "SHOT AND POSE: close-up of the back of one hand raised softly in front of the black dress, the fingers gracefully spread and "
              "slightly arched as if reaching, the wrist turned a little toward the light, the gold hand piece (kaff) worn on the back of "
              "the hand and wrist in the exact centre of the frame, black sleeve blurred behind.",
}


# a bar is not worn: no model in the picture
_BAR = ("Square 1:1 luxury product photograph, photorealistic. One attached reference: the photo of the gold bar. SHAPE LOCK: the exact bar from the photo, "
        "not redesigned: the same proportions, edges, stamps, numbers and letters exactly as they are, nothing added, nothing removed, nothing invented. "
        "SHOT: the bar lies on dark brown velvet, a slight three-quarter angle from above, in the exact centre of the frame, razor sharp, the whole bar visible.")


def prompt(key):
    """The full copy-paste prompt for one kind of piece."""
    if key == "bars":
        return "\n\n".join([_BAR, _SQUARE, "LIGHT AND COLOUR (the site's palette): deep warm black-brown background, almost black; one large soft key light from the "
                            "side making the gold glow, a thin warm rim light, deep quiet shadows.",
                            "NEGATIVE: no people, no hands, no text or logo that is not on the bar itself, no watermark, no other jewelry, no coins, no bright background."])
    if key not in _SHOT:
        return ""
    return "\n\n".join([_HEAD, _LOCK, _SHOT[key], _SQUARE, _FRAME, _WORN, _CLEAR, _FIDELITY, _STYLE, _NEG, _END])
