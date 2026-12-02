# -*- coding: utf-8 -*-
"""Ready prompts for the category pictures of the site (Flow / any image model). One prompt per kind of piece, the same
model and the same look every time, so the staff only changes the model's clothes or character and copies the prompt again.
The prompts are written in English because the image models follow English best; the bot around them speaks Arabic."""

# key, Arabic name, shown in the site's category tiles (the glove is only a prompt)
KINDS = [("necklaces", "العقود", True), ("sets", "الأطقم", True), ("earrings", "الحلق", True), ("rings", "الخواتم", True),
         ("bracelets", "الأساور", True), ("chains", "السلاسل", True), ("belts", "الأحزمة", True), ("gloves", "الكفوف", False)]
NAME = {k: n for k, n, _ in KINDS}
SITE_KEYS = [k for k, _, s in KINDS if s]

_HEAD = ("Vertical 3:4 luxury jewelry category photograph for a gold shop website. Photorealistic high-end editorial jewelry photography. "
         "Two attached references: (1) the MODEL image: keep her exactly as in it, same black dress and same dark brown hijab, nothing "
         "changed in her clothing or colours; (2) the PIECE photo: the jewelry to show.")

_FIDELITY = ("PIECE FIDELITY, ABSOLUTE RULE: the jewelry must be an exact copy of the piece photo. Keep every detail identical: overall shape and "
             "proportions, the exact pattern, every link, bead, plate, stone, engraving, cut-out and edge, the number and the spacing of "
             "all the elements, the pendant and the tassels or drops, the surface texture (polished, matte, granulated, hammered), the "
             "clasp and the thickness. Do not redesign, simplify, smooth, repeat, add, remove, merge or rearrange anything. Do not invent "
             "stones or patterns. Do not change the size relative to the body. The metal is the same warm yellow gold as in the photo, "
             "with its true colour and real reflections, neither orange nor pale. The piece is razor sharp, fully in focus and fully "
             "visible, never hidden, overlapped or shadowed by hair, fabric or fingers. If any detail is unclear, copy it from the "
             "photo rather than guessing.")

_FRAME = ("FRAMING: a tight crop where the model's dress and hijab are closed and cover her fully; no neck, no chest and no skin shows except "
          "what the piece needs. Her face is not the subject and does not appear: it is cropped out so it feels like a slightly "
          "off-centre accidental frame of a professional shoot, at most a sliver of the chin or cheek edge at the very border of the "
          "frame, never eyes, never a full face.")

_CLEAR = ("NOTHING COVERS THE PIECE, EXPLICIT COMMAND: the hijab, its ends and folds, the sleeves, the dress, hair and fingers must stay completely "
          "away from the jewelry. No fabric passes over, under or in front of any part of it, no fold falls on it, no shadow darkens it. "
          "The hijab is pinned tight and held close to the body in a clean structured style with firm edges, so no loose end hangs "
          "or drifts over the piece. Every part of the piece, from edge to edge, is visible.")

_STYLE = ("LIGHT AND COLOUR (the site's palette): deep warm black-brown studio background, almost black, with a very soft warm gradient; the black dress "
          "and the dark brown hijab melt into it; one large soft key light from the side-front that makes the gold glow with rich "
          "specular highlights and fine texture, a thin warm rim light on the fabric edge, quiet deep shadows. Luxurious, calm, modern, "
          "gold-and-black campaign look. Real fabric and skin texture, natural manicure where a hand shows.")

_NEG = ("NEGATIVE: no text, no watermark, no logo, no visible face, no eyes, no bare neck, no bare chest, no cleavage, no extra jewelry, no "
        "second piece, no changed or invented jewelry design, no blurry or melted details, no extra or missing fingers, no distorted "
        "hands, no bright or pastel background, no fabric covering the jewelry, no hijab over the jewelry, no hijab ends falling on the piece, no sleeve over the piece.")

# the shot of each kind of piece (the model, her dress and her hijab come from the model image)
_SHOT = {
    "necklaces": "SHOT AND POSE: chest-level crop of the closed black dress under the hijab. The model lifts the necklace delicately with the "
                 "fingertips of both hands at the two sides of the chain, at the height of her collarbone, elbows relaxed, as if she is "
                 "showing it with pride; the necklace hangs in the exact centre, front view, symmetrical, its full length visible down to "
                 "the lowest pendant or tassel. Her fingers touch only the chain's outer edge and never cover the design.",
    "sets": "SHOT AND POSE: upper-body crop from the hijab edge down to the waist, a graceful slight three-quarter turn of the shoulders, the head "
            "tilted gently away so the face stays out of the frame. One hand rests lightly on the chest beside the necklace, fingers open and "
            "clear of it, as if presenting it. The whole set is worn and visible: necklace, both earrings, and the bracelet or ring if the "
            "set has them. Each piece is complete and sharp.",
    "earrings": "SHOT AND POSE: tight three-quarter side view of the ear area, the model turns her head softly away from the camera and lifts "
                "her chin a little, one hand gently touching the edge of the hijab behind the ear with the fingertips, the earring hanging "
                "free in the centre-right of the frame. The hijab is drawn tight and clean around the ear so the earlobe and the earring "
                "are fully clear. Face cropped out.",
    "rings": "SHOT AND POSE: close-up of one elegant hand raised in front of the black dress at chest height, the back of the hand toward the "
             "camera, the ring finger slightly extended and the other fingers softly curled, the wrist turned a little as if admiring the "
             "ring. The ring is in the exact centre of the frame; the black fabric is blurred behind.",
    "bracelets": "SHOT AND POSE: close-up of a forearm and wrist lifted in front of the chest, the other hand lightly adjusting the bracelet from the "
                 "side without covering it, a closed black sleeve ending just above the wrist. The bracelet on the wrist is sharp in the "
                 "exact centre of the frame, the dress blurred behind.",
    "chains": "SHOT AND POSE: chest-level crop of the closed black dress under the hijab, one hand lifting the fine chain slightly with two "
              "fingertips at one side so it falls in a soft curve, every link visible and sharp, the pendant (if any) hanging free in the "
              "exact centre. The fingers never cover the pendant.",
    "belts": "SHOT AND POSE: waist-level crop from under the chest to the hips on the closed black dress, the model standing in an elegant "
             "poised stance with one hand resting lightly on the hip beside the belt (never on it) and the other hand relaxed at her side, "
             "the belt at the waist, centred, its full width and every detail sharp.",
    "gloves": "SHOT AND POSE: close-up of the back of one hand raised softly in front of the black dress, the fingers gracefully spread and "
              "slightly arched as if reaching, the wrist turned a little toward the light, the gold hand piece (kaff) worn on the back of "
              "the hand and wrist in the exact centre of the frame, black sleeve blurred behind.",
}


def prompt(key):
    """The full copy-paste prompt for one kind of piece."""
    if key not in _SHOT:
        return ""
    return "\n\n".join([_HEAD, _SHOT[key], _FRAME, _CLEAR, _FIDELITY, _STYLE, _NEG])
