# -*- coding: utf-8 -*-
"""Ready prompts for the category pictures of the site (Flow / any image model). One prompt per kind of piece, the same
model and the same look every time, so the staff only changes the model's clothes or character and copies the prompt again.
The prompts are written in English because the image models follow English best; the bot around them speaks Arabic."""

# key, Arabic name, shown in the site's category tiles (the glove is only a prompt)
KINDS = [("necklaces", "العقود", True), ("sets", "الأطقم", True), ("earrings", "الحلق", True), ("rings", "الخواتم", True),
         ("bracelets", "الأساور", True), ("chains", "السلاسل", True), ("belts", "الأحزمة", True), ("gloves", "الكفوف", False)]
NAME = {k: n for k, n, _ in KINDS}
SITE_KEYS = [k for k, _, s in KINDS if s]

_HEAD = ("Vertical 3:4 luxury jewelry category photograph for a gold shop website tile. Photorealistic editorial beauty-and-jewelry "
         "photography. Use the attached model reference image: the same woman, same face, same skin tone, same proportions. "
         "Use the attached piece photo as the exact jewelry design and reproduce it faithfully, true 21k warm yellow gold, nothing added "
         "or changed in the design.")

_HIJAB = ("HIJAB: a tight, smooth, tailored hijab in a soft warm taupe-brown (change this colour freely), pinned neatly and held close to the "
          "head and neck with crisp, well-defined edges and clean structured folds, no loose or billowing fabric. It frames the face and "
          "never covers, touches or shadows the jewelry. {open}")

_STYLE = ("LIGHT AND COLOUR: soft warm beige-nude studio background with a gentle gradient, large soft key light from the front-left, "
          "subtle fill, a delicate highlight along the gold so the metal glows and the fine texture is clear. Calm, premium, modern, "
          "high-end jewelry campaign. Natural realistic skin with visible texture, modest elegant clothing, clean natural manicure "
          "where hands show.")

_NEG = ("NEGATIVE: no text, no watermark, no logo, no extra jewelry beyond the piece shown, no heavy makeup, no extra fingers, no "
        "distorted hands or jewelry, no busy background, no harsh shadows, no hijab covering the piece, no loose fabric over the gold.")

# what is different for every kind of piece
_SHOT = {
    "necklaces": ("SHOT: upper-chest crop from just under the lips to the bottom of the collarbone, the face cut at the nose so only the "
                  "lips and chin show, head slightly tilted down. Both hands lift the chain gently with the fingertips on both sides at "
                  "chest height, the pendant hanging in the exact centre of the frame. The necklace is the sharp hero.",
                  "The hijab is wrapped tight around the neck and pinned at the side, leaving the neckline and chest completely open."),
    "sets": ("SHOT: elegant upper-body crop from the top of the head to the chest, slight three-quarter turn, soft calm gaze past the "
             "camera. The full set is worn together and clearly visible: necklace on the chest and both earrings hanging from the "
             "ears. The jewelry is the hero, the face is secondary.",
             "The hijab is pulled back and held tight so both earlobes are fully visible and the neckline and chest stay open."),
    "earrings": ("SHOT: tight beauty close-up of the side of the head, three-quarter profile, one ear and the earring in sharp focus in "
                 "the centre-right of the frame, cheek and jaw softly blurred. A second earring is seen softly on the far side only if "
                 "natural. The earring hangs freely and catches the light.",
                 "The hijab is wrapped tight behind and above the ear, leaving the whole ear and earlobe uncovered, the edge neat and strong."),
    "rings": ("SHOT: close-up of a graceful hand with the ring on the ring finger, the hand raised softly beside the cheek touching the "
              "edge of the hijab with the fingertips, fingers relaxed and long, the ring in sharp focus in the centre of the frame, "
              "cheek and hijab softly blurred behind.",
              "The hijab is tight and neat, framing the hand's background, never touching the ring."),
    "bracelets": ("SHOT: close-up of a forearm and wrist resting naturally in front of the chest, the bracelet worn on the wrist and "
                  "in sharp focus in the centre of the frame, a soft cream sleeve cuff just visible above it. Part of the hijab at "
                  "the top of the frame, softly blurred.",
                  "The hijab is tight and neat at the top of the frame and never touches the wrist or the bracelet."),
    "chains": ("SHOT: tight crop on the neck and collarbone with the lips and chin just visible at the top, the fine gold chain lying "
               "naturally on the skin following the collarbone, one hand gently touching the chain at the side. The chain and its "
               "links are in sharp focus.",
               "The hijab is wrapped tight and high around the jaw and pinned at the side so the neck and collarbone are open."),
    "belts": ("SHOT: waist-level crop from under the chest to the hips, the model standing straight in a soft elegant dress, hands "
              "resting lightly at the sides, the gold belt worn at the waist in the centre of the frame in sharp focus. The face is "
              "not shown.",
              "The hijab falls neat and structured to the chest only, never reaching the belt; the belt area is clear."),
    "gloves": ("SHOT: elegant close-up of the back of one hand held softly in front of the chest, the gold hand piece (kaff) worn on "
               "the back of the hand and wrist in sharp focus in the centre of the frame, fingers relaxed and slightly apart. The "
               "other hand and the hijab are softly blurred behind.",
               "The hijab is tight and neat at the top of the frame and never touches the hand piece."),
}


def prompt(key):
    """The full copy-paste prompt for one kind of piece."""
    if key not in _SHOT:
        return ""
    shot, openline = _SHOT[key]
    return "\n\n".join([_HEAD, shot, _HIJAB.format(open=openline), _STYLE, _NEG])
