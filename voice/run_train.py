#!/usr/bin/env python3
"""Runner for openwakeword train.py with an OOV-phoneme fallback.

The stock pipeline downloads a DeepPhonemizer model from a dead S3 URL when
any word is missing from CMUdict (e.g., "glados"). We patch
pronouncing.phones_for_word to answer OOV words via espeak IPA -> CMU mapping,
so the download path is never taken.
"""

import runpy
import sys

import pronouncing

# Explicit CMU phonemes for our target word (GLEI-doss)
_OOV_MAP = {
    "glados": ["K", "L", "EY1", "D", "AO1", "S"],
}

# Minimal IPA -> CMU fallback table (enough for plausible adversarial candidates)
_IPA_TO_CMU = {
    "a": "AA", "æ": "AE", "ə": "AH", "ɒ": "AO", "ɑ": "AA", "ɔ": "AO",
    "ɔː": "AO", "ʌ": "AH", "eɪ": "EY", "iː": "IY", "ɛ": "EH", "ɜː": "ER",
    "ɪ": "IH", "oʊ": "OW", "ɔɪ": "OY", "uː": "UW", "ʊ": "UH",
    "b": "B", "d": "D", "dʒ": "JH", "f": "F", "g": "G", "h": "H",
    "j": "DH", "k": "K", "l": "L", "m": "M", "n": "N", "ŋ": "NG",
    "p": "P", "r": "R", "s": "S", "ʃ": "SH", "t": "T", "tʃ": "CH",
    "θ": "TH", "v": "V", "w": "W", "x": "K", "j̊": "JH", "z": "Z",
    "ʒ": "ZH", "ð": "DH",
}


def _ipa_to_cmu(ipa: str) -> list[str]:
    out = []
    for sym in ipa.replace("ˈ", "").replace(".", " ").split():
        cmu = _IPA_TO_CMU.get(sym)
        if cmu and cmu not in ("B", "D", "F", "G", "H", "K", "L", "M", "N", "P", "R", "S", "T", "V", "W", "Z"):
            out.append(cmu + "1")  # primary stress on first vowel-ish symbol
        elif cmu:
            out.append(cmu)
    return out or ["AH0"]


_orig_phones_for_word = pronouncing.phones_for_word


def _patched_phones_for_word(word: str):
    result = _orig_phones_for_word(word)
    if result:
        return result
    low = word.lower().strip(".,!?")
    if low in _OOV_MAP:
        return list(_OOV_MAP[low])
    try:
        from espeak_phonemizer import Phonemizer

        ipa = " ".join(Phonemizer(lang="en-us").phonemize(low))
        cmu = _ipa_to_cmu(ipa)
        print(f"[runner] OOV '{word}' -> {cmu} (via espeak IPA: {ipa})")
        return cmu
    except Exception as e:  # noqa: BLE001
        print(f"[runner] OOV fallback for '{word}': {e}; using neutral vowel")
        return ["AH0"]


pronouncing.phones_for_word = _patched_phones_for_word

# train.py does `import pronouncing` then calls pronouncing.phones_for_word,
# so patching the module attribute is sufficient.
sys.argv = [
    "train.py",
    "--training_config", "glados_train.yml",
    "--generate_clips", "--augment_clips", "--train_model",
]
runpy.run_path("oww-repo/openwakeword/train.py", run_name="__main__")
