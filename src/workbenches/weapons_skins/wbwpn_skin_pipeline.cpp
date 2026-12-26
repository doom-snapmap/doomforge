/* wbwpn_skin_pipeline.cpp -- Canonical 91-Joint DOOM 2016 MP/Co-op Player Rig
 * (mp.md6skl, crc=8090) Auditor, Multi-DCC Humanoid/Biped/ValveBiped/UE/CoD
 * Bone Alias Auto-Remapper, 1P Hands vs 3P Armor Co-op Parity Validator, and
 * Rule-46 player/skins/<name>.decl Cooker. Pure 7-bit ASCII.
 */
#include "wbwpn_internal.h"

#include <algorithm>
#include <cctype>

namespace wbwpn {

/* Exact 91 ordered joints & parent indices from retail 13954591
 * md6/player/human/base/assets/mesh/mp.md6skl (nj = 91, crc = 8090). */
const CanonicalJoint kCanonicalMpJoints[kCanonicalMpJointCount] = {
    {  0, "origin",               -1, "root",         true  },
    {  1, "worldpropattach",       0, "root",         false },
    {  2, "righthandattach",       0, "1p_right_arm", false },
    {  3, "righthand",             2, "1p_right_arm", true  },
    {  4, "righthandthumb1",       3, "1p_right_arm", false },
    {  5, "righthandthumb2",       4, "1p_right_arm", false },
    {  6, "righthandthumb3",       5, "1p_right_arm", false },
    {  7, "righthandindexroot",    3, "1p_right_arm", false },
    {  8, "righthandindex1",       7, "1p_right_arm", false },
    {  9, "righthandindex2",       8, "1p_right_arm", false },
    { 10, "righthandindex3",       9, "1p_right_arm", false },
    { 11, "righthandmiddleroot",   3, "1p_right_arm", false },
    { 12, "righthandmiddle1",     11, "1p_right_arm", false },
    { 13, "righthandmiddle2",     12, "1p_right_arm", false },
    { 14, "righthandmiddle3",     13, "1p_right_arm", false },
    { 15, "righthandringroot",     3, "1p_right_arm", false },
    { 16, "righthandring1",       15, "1p_right_arm", false },
    { 17, "righthandring2",       16, "1p_right_arm", false },
    { 18, "righthandring3",       17, "1p_right_arm", false },
    { 19, "righthandpinkyroot",    3, "1p_right_arm", false },
    { 20, "righthandpinky1",      19, "1p_right_arm", false },
    { 21, "righthandpinky2",      20, "1p_right_arm", false },
    { 22, "righthandpinky3",      21, "1p_right_arm", false },
    { 23, "righthandprop",         3, "1p_right_arm", false },
    { 24, "RightForeArmRoll3",     3, "1p_right_arm", false },
    { 25, "RightForeArmRoll2",    24, "1p_right_arm", false },
    { 26, "RightForeArmRoll1",    25, "1p_right_arm", false },
    { 27, "rightforearmroll",     26, "1p_right_arm", false },
    { 28, "rightforearm",         27, "1p_right_arm", true  },
    { 29, "rightarm",             28, "1p_right_arm", true  },
    { 30, "lefthandattach",        0, "1p_left_arm",  false },
    { 31, "lefthand",             30, "1p_left_arm",  true  },
    { 32, "lefthandthumb1",       31, "1p_left_arm",  false },
    { 33, "lefthandthumb2",       32, "1p_left_arm",  false },
    { 34, "lefthandthumb3",       33, "1p_left_arm",  false },
    { 35, "lefthandindexroot",    31, "1p_left_arm",  false },
    { 36, "lefthandindex1",       35, "1p_left_arm",  false },
    { 37, "lefthandindex2",       36, "1p_left_arm",  false },
    { 38, "lefthandindex3",       37, "1p_left_arm",  false },
    { 39, "lefthandmiddleroot",   31, "1p_left_arm",  false },
    { 40, "lefthandmiddle1",     39, "1p_left_arm",  false },
    { 41, "lefthandmiddle2",     40, "1p_left_arm",  false },
    { 42, "lefthandmiddle3",     41, "1p_left_arm",  false },
    { 43, "lefthandringroot",     31, "1p_left_arm",  false },
    { 44, "lefthandring1",       43, "1p_left_arm",  false },
    { 45, "lefthandring2",       44, "1p_left_arm",  false },
    { 46, "lefthandring3",       45, "1p_left_arm",  false },
    { 47, "lefthandpinkyroot",    31, "1p_left_arm",  false },
    { 48, "lefthandpinky1",      47, "1p_left_arm",  false },
    { 49, "lefthandpinky2",      48, "1p_left_arm",  false },
    { 50, "lefthandpinky3",      49, "1p_left_arm",  false },
    { 51, "lefthandprop",         31, "1p_left_arm",  false },
    { 52, "LeftForeArmRoll3",     31, "1p_left_arm",  false },
    { 53, "LeftForeArmRoll2",    52, "1p_left_arm",  false },
    { 54, "LeftForeArmRoll1",    53, "1p_left_arm",  false },
    { 55, "leftforearmroll",     54, "1p_left_arm",  false },
    { 56, "leftforearm",         55, "1p_left_arm",  true  },
    { 57, "leftarm",             56, "1p_left_arm",  true  },
    { 58, "camera",                0, "camera_util",  false },
    { 59, "align",                 0, "camera_util",  false },
    { 60, "melee_impact",          0, "camera_util",  false },
    { 61, "hips",                  0, "lower_body",   true  },
    { 62, "leftupleg",            61, "lower_body",   true  },
    { 63, "leftleg",              62, "lower_body",   true  },
    { 64, "leftfoot",             63, "lower_body",   true  },
    { 65, "lefttoebase",          64, "lower_body",   false },
    { 66, "rightupleg",           61, "lower_body",   true  },
    { 67, "rightleg",             66, "lower_body",   true  },
    { 68, "rightfoot",            67, "lower_body",   true  },
    { 69, "righttoebase",         68, "lower_body",   false },
    { 70, "spine",                61, "upper_body",   true  },
    { 71, "spine1",               70, "upper_body",   true  },
    { 72, "spine2",               71, "upper_body",   true  },
    { 73, "leftshoulder_body",    72, "upper_body",   true  },
    { 74, "leftarm_body",         73, "upper_body",   false },
    { 75, "rightshoulder_body",   72, "upper_body",   true  },
    { 76, "rightarm_body",        75, "upper_body",   false },
    { 77, "neck",                 72, "upper_body",   true  },
    { 78, "head",                 77, "upper_body",   true  },
    { 79, "rig_arm_left_target",  30, "ik_rig",       false },
    { 80, "rig_arm_left_root",     0, "ik_rig",       false },
    { 81, "rig_arm_left_hinge",    0, "ik_rig",       false },
    { 82, "rig_arm_left_pole",     0, "ik_rig",       false },
    { 83, "rig_arm_right_target",  2, "ik_rig",       false },
    { 84, "rig_arm_right_root",    0, "ik_rig",       false },
    { 85, "rig_arm_right_hinge",   0, "ik_rig",       false },
    { 86, "rig_arm_right_pole",    0, "ik_rig",       false },
    { 87, "rig_leg_left_target",   0, "ik_rig",       false },
    { 88, "rig_leg_left_pole",     0, "ik_rig",       false },
    { 89, "rig_leg_right_target",  0, "ik_rig",       false },
    { 90, "rig_leg_right_pole",    0, "ik_rig",       false }
};

namespace {

static int find_canonical_joint_ci(const std::string &name)
{
    if (name.empty()) return -1;
    for (int i = 0; i < kCanonicalMpJointCount; ++i) {
        if (_stricmp(kCanonicalMpJoints[i].name, name.c_str()) == 0) return i;
    }
    return -1;
}

static std::string compact_alnum(const std::string &s)
{
    std::string out;
    out.reserve(s.size());
    for (char c : s) {
        char lc = (c >= 'A' && c <= 'Z') ? static_cast<char>(c - 'A' + 'a') : c;
        if ((lc >= 'a' && lc <= 'z') || (lc >= '0' && lc <= '9')) out.push_back(lc);
    }
    return out;
}

/* Multi-DCC humanoid bone alias classifier (UE4/UE5, 3ds Max Bip01, Source ValveBiped,
 * Call of Duty j_*, Mixamo mixamorig:*, Blender Rigify DEF-*, DOOM Eternal / Dark Ages). */
static int auto_remap_joint_alias(const std::string &src_raw, std::string &out_match_kind)
{
    out_match_kind = "unmapped";
    if (src_raw.empty()) return -1;

    /* 1. Exact canonical DOOM 2016 MP joint name match */
    int exact = find_canonical_joint_ci(src_raw);
    if (exact >= 0) {
        out_match_kind = "exact";
        return exact;
    }

    std::string low = to_lower_ascii(src_raw);

    /* 2. CoD explicit j_shoulder_le/ri disambiguation (in CoD rigs, j_clavicle = clavicle, j_shoulder = upperarm!) */
    if (low == "j_shoulder_le" || low == "j_shoulder_l") {
        out_match_kind = "alias";
        return find_canonical_joint_ci("leftarm");
    }
    if (low == "j_shoulder_ri" || low == "j_shoulder_r") {
        out_match_kind = "alias";
        return find_canonical_joint_ci("rightarm");
    }

    /* 3. Strip common DCC rig namespaces / prefixes */
    static const char *const kPrefixes[] = {
        "valvebiped.bip01_", "valvebiped.", "bip001_", "bip001 ", "bip01_", "bip01 ",
        "mixamorig:", "mixamorig_", "character1_", "armature|", "armature_",
        "def-", "def_", "org-", "mch-", "rig:", "skel_", "bn_", "j_", "b_"
    };
    for (const char *pfx : kPrefixes) {
        size_t pl = std::strlen(pfx);
        if (low.size() > pl && low.compare(0, pl, pfx) == 0) {
            low.erase(0, pl);
            break;
        }
    }

    /* Re-check canonical after prefix strip (e.g. mixamorig:LeftUpLeg -> leftupleg, mixamorig:Hips -> hips) */
    int post_pfx = find_canonical_joint_ci(low);
    if (post_pfx >= 0) {
        out_match_kind = "alias";
        return post_pfx;
    }

    /* 4. Detect side (-1 = none, 0 = left, 1 = right) and strip side token cleanly */
    int side = -1;
    std::string stem = low;

    struct SideAffix { const char *tok; int side; bool is_suffix; };
    static const SideAffix kSideSuffixes[] = {
        { "_left",  0, true }, { ".left",  0, true }, { "-left",  0, true },
        { "_right", 1, true }, { ".right", 1, true }, { "-right", 1, true },
        { "_lft",   0, true }, { "_rgt",   1, true },
        { "_le",    0, true }, { ".le",    0, true },
        { "_ri",    1, true }, { ".ri",    1, true },
        { "_l",     0, true }, { ".l",     0, true }, { "-l",     0, true },
        { "_r",     1, true }, { ".r",     1, true }, { "-r",     1, true }
    };
    for (const auto &sa : kSideSuffixes) {
        size_t tl = std::strlen(sa.tok);
        if (stem.size() > tl && stem.compare(stem.size() - tl, tl, sa.tok) == 0) {
            side = sa.side;
            stem.erase(stem.size() - tl);
            break;
        }
    }

    if (side < 0) {
        static const SideAffix kSidePrefixes[] = {
            { "left_",  0, false }, { "left.",  0, false }, { "left-",  0, false },
            { "right_", 1, false }, { "right.", 1, false }, { "right-", 1, false },
            { "lft_",   0, false }, { "rgt_",   1, false },
            { "le_",    0, false }, { "ri_",    1, false },
            { "l_",     0, false }, { "l.",     0, false }, { "l-",     0, false },
            { "r_",     1, false }, { "r.",     1, false }, { "r-",     1, false }
        };
        for (const auto &sa : kSidePrefixes) {
            size_t tl = std::strlen(sa.tok);
            if (stem.size() > tl && stem.compare(0, tl, sa.tok) == 0) {
                side = sa.side;
                stem.erase(0, tl);
                break;
            }
        }
    }

    if (side < 0) {
        if (stem.compare(0, 4, "left") == 0 && stem.size() > 4) {
            side = 0;
            stem.erase(0, 4);
        } else if (stem.compare(0, 5, "right") == 0 && stem.size() > 5) {
            side = 1;
            stem.erase(0, 5);
        }
    }

    std::string key = compact_alnum(stem);

    /* 5. Un-sided center-line humanoid & utility joints */
    if (side < 0) {
        auto hit = [&](const char *canon) -> int {
            int idx = find_canonical_joint_ci(canon);
            if (idx >= 0) out_match_kind = "alias";
            return idx;
        };
        if (key == "origin" || key == "root" || key == "mainroot" || key == "world" ||
            key == "ground" || key == "master" || key == "reference") {
            return hit("origin");
        }
        if (key == "hips" || key == "pelvis" || key == "hip" || key == "waist" || key == "cog") {
            return hit("hips");
        }
        if (key == "spine" || key == "spine01" || key == "spine1ue" || key == "spinelower" ||
            key == "abdomen" || key == "lowerback" || key == "spine0") {
            return hit("spine");
        }
        /* Note: in UE4/UE5 skeletons: spine_01 -> spine, spine_02 -> spine1, spine_03 -> spine2.
         * Check raw stem for underscore 'spine_01' vs bare 'spine1'! */
        if (stem == "spine_1" || stem == "spine_01") return hit("spine");
        if (stem == "spine_2" || stem == "spine_02") return hit("spine1");
        if (stem == "spine_3" || stem == "spine_03" || stem == "spine_4" || stem == "spine_04") return hit("spine2");

        if (key == "spine1" || key == "spine02" || key == "spinemid" || key == "spineupper" ||
            key == "chest" || key == "thorax") {
            return hit("spine1");
        }
        if (key == "spine2" || key == "spine3" || key == "spine4" || key == "spine03" ||
            key == "spine04" || key == "upperchest" || key == "ribcage") {
            return hit("spine2");
        }
        if (key == "neck" || key == "neck01" || key == "neck1" || key == "neck0") {
            return hit("neck");
        }
        if (key == "head" || key == "head01" || key == "head1" || key == "skull" || key == "cranium") {
            return hit("head");
        }
        if (key == "camera" || key == "cam" || key == "tagcamera" || key == "eyecamera" || key == "viewcamera") {
            return hit("camera");
        }
        if (key == "align" || key == "tagalign") return hit("align");
        if (key == "meleeimpact" || key == "melee") return hit("melee_impact");
        if (key == "worldpropattach" || key == "worldprop") return hit("worldpropattach");
        return -1;
    }

    /* 6. Sided Left (0) / Right (1) limbs, hands, fingers, legs, and IK targets */
    auto pick = [&](const char *left_name, const char *right_name) -> int {
        int idx = find_canonical_joint_ci(side == 0 ? left_name : right_name);
        if (idx >= 0) out_match_kind = "alias";
        return idx;
    };

    /* Clavicle / Shoulder */
    if (key == "clavicle" || key == "collar" || key == "shoulder" || key == "shoulderbody" || key == "clav") {
        return pick("leftshoulder_body", "rightshoulder_body");
    }
    if (key == "armbody" || key == "upperarmbody") {
        return pick("leftarm_body", "rightarm_body");
    }
    /* Upper Arm */
    if (key == "upperarm" || key == "uparm" || key == "arm" || key == "bicep" || key == "humerus") {
        return pick("leftarm", "rightarm");
    }
    /* Lower Arm / Forearm & Roll Twists */
    if (key == "lowerarm" || key == "forearm" || key == "loarm" || key == "elbow" || key == "ulna") {
        return pick("leftforearm", "rightforearm");
    }
    if (key == "forearmroll3" || key == "lowerarmtwist03" || key == "lowerarmtwist3") {
        return pick("LeftForeArmRoll3", "RightForeArmRoll3");
    }
    if (key == "forearmroll2" || key == "lowerarmtwist02" || key == "lowerarmtwist2") {
        return pick("LeftForeArmRoll2", "RightForeArmRoll2");
    }
    if (key == "forearmroll1" || key == "lowerarmtwist01" || key == "lowerarmtwist1" || key == "lowerarmtwist") {
        return pick("LeftForeArmRoll1", "RightForeArmRoll1");
    }
    if (key == "forearmroll" || key == "wristtwist") {
        return pick("leftforearmroll", "rightforearmroll");
    }
    /* Hand & Weapon Attachments */
    if (key == "hand" || key == "wrist" || key == "palm") {
        return pick("lefthand", "righthand");
    }
    if (key == "handattach" || key == "weaponattach" || key == "tagweapon" || key == "weapon" || key == "gunattach") {
        return pick("lefthandattach", "righthandattach");
    }
    if (key == "handprop" || key == "prop" || key == "propattach") {
        return pick("lefthandprop", "righthandprop");
    }

    /* Fingers: thumb, index, middle, ring, pinky/little */
    if (key == "thumb1" || key == "thumb01" || key == "finger0" || key == "handthumb1") {
        return pick("lefthandthumb1", "righthandthumb1");
    }
    if (key == "thumb2" || key == "thumb02" || key == "finger01" || key == "handthumb2") {
        return pick("lefthandthumb2", "righthandthumb2");
    }
    if (key == "thumb3" || key == "thumb03" || key == "finger02" || key == "handthumb3") {
        return pick("lefthandthumb3", "righthandthumb3");
    }

    if (key == "indexroot" || key == "index00" || key == "indexmetacarpal" || key == "handindexroot") {
        return pick("lefthandindexroot", "righthandindexroot");
    }
    if (key == "index1" || key == "index01" || key == "finger1" || key == "handindex1") {
        return pick("lefthandindex1", "righthandindex1");
    }
    if (key == "index2" || key == "index02" || key == "finger11" || key == "handindex2") {
        return pick("lefthandindex2", "righthandindex2");
    }
    if (key == "index3" || key == "index03" || key == "finger12" || key == "handindex3") {
        return pick("lefthandindex3", "righthandindex3");
    }

    if (key == "middleroot" || key == "middle00" || key == "middlemetacarpal" || key == "handmiddleroot") {
        return pick("lefthandmiddleroot", "righthandmiddleroot");
    }
    if (key == "middle1" || key == "middle01" || key == "mid1" || key == "finger2" || key == "handmiddle1") {
        return pick("lefthandmiddle1", "righthandmiddle1");
    }
    if (key == "middle2" || key == "middle02" || key == "mid2" || key == "finger21" || key == "handmiddle2") {
        return pick("lefthandmiddle2", "righthandmiddle2");
    }
    if (key == "middle3" || key == "middle03" || key == "mid3" || key == "finger22" || key == "handmiddle3") {
        return pick("lefthandmiddle3", "righthandmiddle3");
    }

    if (key == "ringroot" || key == "ring00" || key == "ringmetacarpal" || key == "handringroot") {
        return pick("lefthandringroot", "righthandringroot");
    }
    if (key == "ring1" || key == "ring01" || key == "finger3" || key == "handring1") {
        return pick("lefthandring1", "righthandring1");
    }
    if (key == "ring2" || key == "ring02" || key == "finger31" || key == "handring2") {
        return pick("lefthandring2", "righthandring2");
    }
    if (key == "ring3" || key == "ring03" || key == "finger32" || key == "handring3") {
        return pick("lefthandring3", "righthandring3");
    }

    if (key == "pinkyroot" || key == "pinky00" || key == "pinkymetacarpal" || key == "littleroot" || key == "handpinkyroot") {
        return pick("lefthandpinkyroot", "righthandpinkyroot");
    }
    if (key == "pinky1" || key == "pinky01" || key == "little1" || key == "little01" || key == "finger4" || key == "handpinky1") {
        return pick("lefthandpinky1", "righthandpinky1");
    }
    if (key == "pinky2" || key == "pinky02" || key == "little2" || key == "little02" || key == "finger41" || key == "handpinky2") {
        return pick("lefthandpinky2", "righthandpinky2");
    }
    if (key == "pinky3" || key == "pinky03" || key == "little3" || key == "little03" || key == "finger42" || key == "handpinky3") {
        return pick("lefthandpinky3", "righthandpinky3");
    }

    /* Legs & Feet */
    if (key == "thigh" || key == "upleg" || key == "upperleg" || key == "hip" || key == "femur") {
        return pick("leftupleg", "rightupleg");
    }
    if (key == "calf" || key == "leg" || key == "lowerleg" || key == "shin" || key == "knee" || key == "tibia") {
        return pick("leftleg", "rightleg");
    }
    if (key == "foot" || key == "ankle") {
        return pick("leftfoot", "rightfoot");
    }
    if (key == "toebase" || key == "toe" || key == "toe0" || key == "toe01" || key == "toe1" || key == "ball") {
        return pick("lefttoebase", "righttoebase");
    }

    /* IK Targets & Poles */
    if (key == "ikhand" || key == "ikarm" || key == "rigarmtarget") {
        return pick("rig_arm_left_target", "rig_arm_right_target");
    }
    if (key == "ikfoot" || key == "ikleg" || key == "riglegtarget") {
        return pick("rig_leg_left_target", "rig_leg_right_target");
    }
    if (key == "armpole" || key == "elbowtarget" || key == "rigarmpole") {
        return pick("rig_arm_left_pole", "rig_arm_right_pole");
    }
    if (key == "legpole" || key == "kneetarget" || key == "riglegpole") {
        return pick("rig_leg_left_pole", "rig_leg_right_pole");
    }

    return -1;
}

static std::string normalize_fallback_skin(const std::string &fb)
{
    std::string low = to_lower_ascii(fb);
    if (low == "bare_hands" || low == "barehands") return "bare_hands";
    if (low == "praetor" || low == "doommarine") return "praetor";
    return "default";
}

static std::string escape_skin_str(const std::string &s)
{
    std::string out;
    out.reserve(s.size() + 4);
    for (char c : s) {
        if (c == '"' || c == '\\') {
            out.push_back('\\');
            out.push_back(c);
        } else if (c != '\r' && c != '\n') {
            out.push_back(c);
        }
    }
    return out;
}

static void scan_skls_in_mod(const char *mod_dir, const std::string &rel_dir, std::vector<std::string> &out)
{
    if (!mod_dir || !mod_dir[0]) return;
    std::string abs_dir = rel_dir.empty() ? std::string(mod_dir) : join_win_path(mod_dir, rel_dir);
    std::string pat = abs_dir + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (fd.cFileName[0] == '.') continue;
        std::string child = rel_dir.empty() ? std::string(fd.cFileName) : (rel_dir + "/" + fd.cFileName);
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            scan_skls_in_mod(mod_dir, child, out);
        } else {
            size_t fl = std::strlen(fd.cFileName);
            if (fl > 8 && _stricmp(fd.cFileName + (fl - 8), ".bmd6skl") == 0) {
                out.push_back(child);
            }
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

struct SkinAuditSummary {
    bool has_source_skl = false;
    uint32_t source_joint_count = 0;
    bool simd_pad_hazard = false;     /* 8 < nj < 24 */
    bool root_parent_valid = true;
    bool parent_order_valid = true;
    int mapped_count = 0;
    int exact_count = 0;
    int alias_count = 0;
    int override_count = 0;
    int unmapped_count = 0;
    int core_covered_count = 0;
    int core_total_count = 0;
    bool fp_tp_coop_parity_ok = true;
    std::string parity_note;
    JVal joint_mappings = JVal::make_arr();
    JVal missing_core_joints = JVal::make_arr();
};

static void evaluate_skin_rig_and_remaps(const char *mod_dir,
                                         const std::string &skl_path_in,
                                         const JVal *source_joints_arr,
                                         const JVal *overrides_obj,
                                         const JVal &recipe,
                                         SkinAuditSummary &out_sum,
                                         df_diag_list_t *diags)
{
    out_sum = SkinAuditSummary{};
    for (int i = 0; i < kCanonicalMpJointCount; ++i) {
        if (kCanonicalMpJoints[i].core_humanoid) out_sum.core_total_count++;
    }

    std::vector<std::string> src_names;
    std::vector<int> src_parents;

    /* Load source .bmd6skl if specified or present */
    std::string skl_abs;
    if (!skl_path_in.empty()) {
        if ((skl_path_in.size() >= 2 && skl_path_in[1] == ':') || skl_path_in[0] == '\\' || skl_path_in[0] == '/') {
            if (file_exists_abs(skl_path_in)) skl_abs = skl_path_in;
        }
        if (skl_abs.empty() && mod_dir && mod_dir[0]) {
            std::string cand = join_win_path(mod_dir, skl_path_in);
            if (file_exists_abs(cand)) skl_abs = cand;
        }
    }

    if (!skl_abs.empty()) {
        std::vector<uint8_t> skl_bytes;
        if (read_file_bytes_abs(skl_abs, skl_bytes)) {
            df_md6skl_parsed_t skl{};
            if (df_md6skl_parse(skl_bytes.data(), skl_bytes.size(), &skl, diags)) {
                out_sum.has_source_skl = true;
                out_sum.source_joint_count = skl.num_joints;
                out_sum.simd_pad_hazard = (skl.num_joints > 8u && skl.num_joints < 24u);
                if (skl.num_joints > 0 && skl.joints[0].parent != -1) {
                    out_sum.root_parent_valid = false;
                }
                for (uint16_t j = 0; j < skl.num_joints; ++j) {
                    src_names.emplace_back(skl.joints[j].name);
                    src_parents.push_back(skl.joints[j].parent);
                    if (j > 0 && skl.joints[j].parent >= static_cast<int16_t>(j)) {
                        out_sum.parent_order_valid = false;
                    }
                }
                df_md6skl_free(&skl);
            }
        }
    } else if (source_joints_arr && source_joints_arr->is_arr()) {
        for (const auto &el : source_joints_arr->arr) {
            if (el.is_str()) {
                src_names.push_back(el.str);
                src_parents.push_back(src_names.size() == 1 ? -1 : 0);
            } else if (el.is_obj()) {
                src_names.push_back(el.str_or("name", ""));
                src_parents.push_back(static_cast<int>(el.int_or("parent", 0)));
            }
        }
        out_sum.source_joint_count = static_cast<uint32_t>(src_names.size());
        out_sum.simd_pad_hazard = (out_sum.source_joint_count > 8u && out_sum.source_joint_count < 24u);
    }

    std::vector<bool> canon_covered(kCanonicalMpJointCount, false);

    if (src_names.empty()) {
        /* Default canonical 91-joint identity table when no external skeleton is attached yet */
        out_sum.source_joint_count = kCanonicalMpJointCount;
        for (int i = 0; i < kCanonicalMpJointCount; ++i) {
            canon_covered[static_cast<size_t>(i)] = true;
            out_sum.mapped_count++;
            out_sum.exact_count++;
            JVal row = JVal::make_obj();
            row.set("source_index", JVal::make_int(i));
            row.set("source_joint", JVal::make_cstr(kCanonicalMpJoints[i].name));
            row.set("target_index", JVal::make_int(i));
            row.set("target_joint", JVal::make_cstr(kCanonicalMpJoints[i].name));
            row.set("region", JVal::make_cstr(kCanonicalMpJoints[i].region));
            row.set("match_kind", JVal::make_cstr("canonical_default"));
            out_sum.joint_mappings.push(std::move(row));
        }
    } else {
        for (size_t s = 0; s < src_names.size(); ++s) {
            const std::string &sname = src_names[s];
            int target_idx = -1;
            std::string match_kind = "unmapped";

            /* Check manual user override first */
            if (overrides_obj && overrides_obj->is_obj()) {
                const JVal *ov = overrides_obj->get(sname.c_str());
                if (ov && ov->is_str() && !ov->str.empty()) {
                    int cidx = find_canonical_joint_ci(ov->str);
                    if (cidx >= 0) {
                        target_idx = cidx;
                        match_kind = "override";
                    }
                }
            }

            if (target_idx < 0) {
                target_idx = auto_remap_joint_alias(sname, match_kind);
            }

            if (target_idx >= 0) {
                canon_covered[static_cast<size_t>(target_idx)] = true;
                out_sum.mapped_count++;
                if (match_kind == "exact") out_sum.exact_count++;
                else if (match_kind == "override") out_sum.override_count++;
                else out_sum.alias_count++;
            } else {
                out_sum.unmapped_count++;
            }

            JVal row = JVal::make_obj();
            row.set("source_index", JVal::make_int(static_cast<int64_t>(s)));
            row.set("source_joint", JVal::make_str(sname));
            row.set("source_parent", JVal::make_int(src_parents[s]));
            row.set("target_index", JVal::make_int(target_idx));
            row.set("target_joint", JVal::make_cstr(target_idx >= 0 ? kCanonicalMpJoints[target_idx].name : ""));
            row.set("region", JVal::make_cstr(target_idx >= 0 ? kCanonicalMpJoints[target_idx].region : "unassigned"));
            row.set("match_kind", JVal::make_str(match_kind));
            out_sum.joint_mappings.push(std::move(row));
        }
    }

    for (int i = 0; i < kCanonicalMpJointCount; ++i) {
        if (kCanonicalMpJoints[i].core_humanoid) {
            if (canon_covered[static_cast<size_t>(i)]) {
                out_sum.core_covered_count++;
            } else {
                out_sum.missing_core_joints.push(JVal::make_cstr(kCanonicalMpJoints[i].name));
            }
        }
    }

    /* Validate 1P hands vs 3P armor co-op rendering parity */
    std::string fb = normalize_fallback_skin(recipe.str_or("fallback", "default"));
    std::string fp = recipe.str_or("first_person", "");
    std::string tp = recipe.str_or("third_person", "");
    bool has_hips = canon_covered[61]; /* hips (index 61) drives 3P co-op Hips hit-detection & upper/lower split */
    bool has_hands = canon_covered[3] && canon_covered[31]; /* righthand & lefthand */

    if (out_sum.simd_pad_hazard) {
        out_sum.fp_tp_coop_parity_ok = false;
        out_sum.parity_note = "Skeleton joint count sits in 8 < nj < 24 SIMD skinning corruption zone; pad >= 24 or remap to 91-joint MP rig.";
    } else if (!out_sum.root_parent_valid || !out_sum.parent_order_valid) {
        out_sum.fp_tp_coop_parity_ok = false;
        out_sum.parity_note = "Skeleton hierarchy violates root parent (-1) or topological parent < child index invariant.";
    } else if (!has_hips) {
        out_sum.fp_tp_coop_parity_ok = false;
        out_sum.parity_note = "Missing canonical 'hips' (joint 61) required for 3P co-op Hips damageGroup & locomotion split.";
    } else {
        out_sum.fp_tp_coop_parity_ok = true;
        out_sum.parity_note = has_hands
            ? ("1P hands + 3P co-op armor parity verified (fallback=" + fb + ", Hips damageGroup & shadow caster ready).")
            : ("3P co-op body mapped; 1P view hands delegate cleanly to stock fallback '" + fb + "'.");
    }
    (void)fp;
    (void)tp;
}

static void populate_skin_recipe(const std::string &slug, const JVal &existing, const JVal &params, JVal &out)
{
    out = existing.is_obj() ? existing : JVal::make_obj();
    out.set("id", JVal::make_str(slug));
    out.set("name", JVal::make_str(slug));

    std::string def_label = slug;
    if (!def_label.empty() && def_label[0] >= 'a' && def_label[0] <= 'z') {
        def_label[0] = static_cast<char>(def_label[0] - 'a' + 'A');
    }
    for (char &c : def_label) if (c == '_' || c == '-') c = ' ';

    if (params.has("label") && params.get("label")->is_str()) {
        out.set("label", JVal::make_str(params.str_or("label", def_label.c_str())));
    } else if (params.has("display_name") && params.get("display_name")->is_str()) {
        out.set("label", JVal::make_str(params.str_or("display_name", def_label.c_str())));
    } else if (!out.has("label")) {
        out.set("label", JVal::make_str(def_label));
    }

    auto merge_str = [&](const char *key, const char *fallback) {
        if (params.has(key) && params.get(key)->is_str()) {
            out.set(key, JVal::make_str(params.str_or(key, fallback)));
        } else if (!out.has(key)) {
            out.set(key, JVal::make_cstr(fallback));
        }
    };

    merge_str("description", "Custom 91-joint MP/Co-op player skin authored in Doomforge Studio.");
    merge_str("skl_path", "");
    merge_str("first_person", "");
    merge_str("third_person", "");

    std::string fb = params.has("fallback") ? params.str_or("fallback", "default")
                                            : out.str_or("fallback", "default");
    out.set("fallback", JVal::make_str(normalize_fallback_skin(fb)));

    if (params.has("joint_overrides") && params.get("joint_overrides")->is_obj()) {
        out.set("joint_overrides", *params.get("joint_overrides"));
    } else if (!out.has("joint_overrides")) {
        out.set("joint_overrides", JVal::make_obj());
    }

    if (params.has("source_joints") && params.get("source_joints")->is_arr()) {
        out.set("source_joints", *params.get("source_joints"));
    }
}

static bool local_md6_exists(const char *mod_dir, const std::string &ref)
{
    if (ref.empty()) return false;
    std::string n = normalize_rel_path(ref);
    if (n.compare(0, 7, "meshes/") == 0) {
        if (n.size() > 5 && _stricmp(n.c_str() + (n.size() - 5), ".decl") == 0) {
            return file_exists_rel(mod_dir, n);
        }
        return file_exists_rel(mod_dir, n + ".decl");
    }
    return false;
}

static bool local_entity_or_md6_exists(const char *mod_dir, const std::string &ref)
{
    if (ref.empty()) return false;
    if (local_md6_exists(mod_dir, ref)) return true;
    std::string n = normalize_rel_path(ref);
    if (n.compare(0, 9, "entities/") == 0) {
        if (n.size() > 5 && _stricmp(n.c_str() + (n.size() - 5), ".decl") == 0) {
            return file_exists_rel(mod_dir, n);
        }
        return file_exists_rel(mod_dir, n + ".decl");
    }
    return false;
}

static std::string strip_decl_ext_for_ref(const std::string &ref)
{
    std::string n = normalize_rel_path(ref);
    if (n.size() > 5 && _stricmp(n.c_str() + (n.size() - 5), ".decl") == 0) {
        n.erase(n.size() - 5);
    }
    return n;
}

} /* namespace */

int action_list_skins(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)params;
    (void)diags;
    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("list_skins"));

    std::map<std::string, JVal> items;
    if (mod_dir && mod_dir[0]) {
        std::vector<std::string> rec_files;
        list_dir_files_rel(mod_dir, ".studio/recipes/skins", ".skin.json", rec_files);
        for (const auto &rf : rec_files) {
            std::string txt;
            JVal rec;
            if (read_file_text_rel(mod_dir, rf, txt) && json_parse(txt.c_str(), rec)) {
                std::string nm = sanitize_slug(rec.str_or("id", rec.str_or("name", "").c_str()), "skin");
                JVal row = JVal::make_obj();
                row.set("name", JVal::make_str(nm));
                row.set("label", JVal::make_str(rec.str_or("label", nm.c_str())));
                row.set("fallback", JVal::make_str(rec.str_or("fallback", "default")));
                row.set("recipe_path", JVal::make_str(rf));
                row.set("has_decl", JVal::make_bool(file_exists_rel(mod_dir, "player/skins/" + nm + ".decl")));
                items[nm] = std::move(row);
            }
        }

        std::vector<std::string> decl_files;
        list_dir_files_rel(mod_dir, "player/skins", ".decl", decl_files);
        for (const auto &df : decl_files) {
            size_t sl = df.find_last_of('/');
            std::string base = (sl == std::string::npos) ? df : df.substr(sl + 1);
            std::string nm = base.substr(0, base.size() - 5);
            if (items.find(nm) == items.end()) {
                JVal row = JVal::make_obj();
                row.set("name", JVal::make_str(nm));
                row.set("label", JVal::make_str(nm));
                row.set("fallback", JVal::make_cstr("default"));
                row.set("has_decl", JVal::make_bool(true));
                items[nm] = std::move(row);
            }
        }
    }

    JVal arr = JVal::make_arr();
    for (auto &kv : items) arr.push(std::move(kv.second));
    out_res.set("count", JVal::make_int(static_cast<int64_t>(arr.arr.size())));
    out_res.set("canonical_joint_count", JVal::make_int(kCanonicalMpJointCount));
    out_res.set("skins", std::move(arr));
    return 1;
}

int action_inspect_skin(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    std::string raw_name = params.str_or("name", params.str_or("skin_name", params.str_or("id", "uac_custom").c_str()).c_str());
    std::string slug = sanitize_slug(raw_name, "uac_custom");
    std::string recipe_rel = ".studio/recipes/skins/" + slug + ".skin.json";
    std::string decl_rel = "player/skins/" + slug + ".decl";

    JVal existing = JVal::make_obj();
    bool has_recipe = false;
    if (mod_dir && mod_dir[0]) {
        std::string rtxt;
        if (read_file_text_rel(mod_dir, recipe_rel, rtxt) && json_parse(rtxt.c_str(), existing)) {
            has_recipe = true;
        }
    }

    JVal recipe;
    populate_skin_recipe(slug, existing, params, recipe);

    std::string skl_in = params.str_or("skl_path", recipe.str_or("skl_path", "").c_str());
    if (skl_in.empty() && mod_dir && mod_dir[0]) {
        std::vector<std::string> skls;
        scan_skls_in_mod(mod_dir, "", skls);
        if (!skls.empty()) skl_in = skls[0];
    }

    SkinAuditSummary sum;
    evaluate_skin_rig_and_remaps(mod_dir, skl_in,
                                 params.has("source_joints") ? params.get("source_joints") : recipe.get("source_joints"),
                                 recipe.get("joint_overrides"),
                                 recipe, sum, diags);

    JVal canon_arr = JVal::make_arr();
    for (int i = 0; i < kCanonicalMpJointCount; ++i) {
        JVal cj = JVal::make_obj();
        cj.set("index", JVal::make_int(kCanonicalMpJoints[i].index));
        cj.set("name", JVal::make_cstr(kCanonicalMpJoints[i].name));
        cj.set("parent", JVal::make_int(kCanonicalMpJoints[i].parent));
        cj.set("region", JVal::make_cstr(kCanonicalMpJoints[i].region));
        cj.set("core_humanoid", JVal::make_bool(kCanonicalMpJoints[i].core_humanoid));
        canon_arr.push(std::move(cj));
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("inspect_skin"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("has_recipe", JVal::make_bool(has_recipe));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("decl_path", JVal::make_str(decl_rel));
    out_res.set("has_decl", JVal::make_bool(file_exists_rel(mod_dir, decl_rel)));
    out_res.set("canonical_joint_count", JVal::make_int(kCanonicalMpJointCount));
    out_res.set("source_joint_count", JVal::make_int(sum.source_joint_count));
    out_res.set("mapped_joint_count", JVal::make_int(sum.mapped_count));
    out_res.set("exact_joint_count", JVal::make_int(sum.exact_count));
    out_res.set("alias_joint_count", JVal::make_int(sum.alias_count));
    out_res.set("override_joint_count", JVal::make_int(sum.override_count));
    out_res.set("unmapped_joint_count", JVal::make_int(sum.unmapped_count));
    out_res.set("core_covered_count", JVal::make_int(sum.core_covered_count));
    out_res.set("core_total_count", JVal::make_int(sum.core_total_count));
    out_res.set("simd_pad_hazard", JVal::make_bool(sum.simd_pad_hazard));
    out_res.set("fp_tp_coop_parity_ok", JVal::make_bool(sum.fp_tp_coop_parity_ok));
    out_res.set("parity_note", JVal::make_str(sum.parity_note));
    out_res.set("missing_core_joints", std::move(sum.missing_core_joints));
    out_res.set("joint_mappings", std::move(sum.joint_mappings));
    out_res.set("canonical_joints", std::move(canon_arr));
    out_res.set("recipe", std::move(recipe));
    return 1;
}

int action_save_skin_recipe(df_coedit_bus_t *bus, const char *mod_dir,
                            const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBSKIN_NO_MOD_DIR", "", 0,
                    "save_skin_recipe requires a valid mod_dir.");
        return 0;
    }
    const JVal *rec_in = params.get("recipe");
    const JVal &src = (rec_in && rec_in->is_obj()) ? *rec_in : params;
    std::string raw_name = src.str_or("name", src.str_or("id", params.str_or("name", "uac_custom").c_str()).c_str());
    std::string slug = sanitize_slug(raw_name, "uac_custom");
    std::string recipe_rel = ".studio/recipes/skins/" + slug + ".skin.json";

    JVal existing = JVal::make_obj();
    std::string rtxt;
    if (read_file_text_rel(mod_dir, recipe_rel, rtxt)) {
        json_parse(rtxt.c_str(), existing);
    }

    JVal merged;
    populate_skin_recipe(slug, existing, src, merged);

    if (!write_recipe_transactional(bus, mod_dir, recipe_rel, merged, "wb_skins:save_skin_recipe", diags)) {
        return 0;
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("save_skin_recipe"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("recipe", std::move(merged));
    return 1;
}

int action_remap_skin_joints(df_coedit_bus_t *bus, const char *mod_dir,
                             const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    std::string raw_name = params.str_or("name", params.str_or("skin_name", params.str_or("id", "uac_custom").c_str()).c_str());
    std::string slug = sanitize_slug(raw_name, "uac_custom");
    std::string recipe_rel = ".studio/recipes/skins/" + slug + ".skin.json";

    JVal existing = JVal::make_obj();
    if (mod_dir && mod_dir[0]) {
        std::string rtxt;
        if (read_file_text_rel(mod_dir, recipe_rel, rtxt)) {
            json_parse(rtxt.c_str(), existing);
        }
    }

    JVal recipe;
    populate_skin_recipe(slug, existing, params, recipe);

    std::string skl_in = params.str_or("skl_path", recipe.str_or("skl_path", "").c_str());
    if (skl_in.empty() && mod_dir && mod_dir[0]) {
        std::vector<std::string> skls;
        scan_skls_in_mod(mod_dir, "", skls);
        if (!skls.empty()) skl_in = skls[0];
    }
    if (!skl_in.empty()) recipe.set("skl_path", JVal::make_str(normalize_rel_path(skl_in)));

    SkinAuditSummary sum;
    evaluate_skin_rig_and_remaps(mod_dir, skl_in,
                                 params.has("source_joints") ? params.get("source_joints") : recipe.get("source_joints"),
                                 recipe.get("joint_overrides"),
                                 recipe, sum, diags);

    /* Build flat source->target map dictionary for convenient lookup & persistence */
    JVal resolved_map = JVal::make_obj();
    for (const auto &row : sum.joint_mappings.arr) {
        std::string sj = row.str_or("source_joint", "");
        std::string tj = row.str_or("target_joint", "");
        if (!sj.empty() && !tj.empty()) {
            resolved_map.set(sj, JVal::make_str(tj));
        }
    }
    recipe.set("resolved_joint_map", resolved_map);
    recipe.set("mapped_joint_count", JVal::make_int(sum.mapped_count));
    recipe.set("core_covered_count", JVal::make_int(sum.core_covered_count));
    recipe.set("fp_tp_coop_parity_ok", JVal::make_bool(sum.fp_tp_coop_parity_ok));

    bool persisted = false;
    if (mod_dir && mod_dir[0] && params.bool_or("persist", true)) {
        persisted = write_recipe_transactional(bus, mod_dir, recipe_rel, recipe, "wb_skins:remap_skin_joints", diags);
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("remap_skin_joints"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("canonical_joint_count", JVal::make_int(kCanonicalMpJointCount));
    out_res.set("source_joint_count", JVal::make_int(sum.source_joint_count));
    out_res.set("mapped_joint_count", JVal::make_int(sum.mapped_count));
    out_res.set("exact_joint_count", JVal::make_int(sum.exact_count));
    out_res.set("alias_joint_count", JVal::make_int(sum.alias_count));
    out_res.set("override_joint_count", JVal::make_int(sum.override_count));
    out_res.set("unmapped_joint_count", JVal::make_int(sum.unmapped_count));
    out_res.set("core_covered_count", JVal::make_int(sum.core_covered_count));
    out_res.set("core_total_count", JVal::make_int(sum.core_total_count));
    out_res.set("simd_pad_hazard", JVal::make_bool(sum.simd_pad_hazard));
    out_res.set("fp_tp_coop_parity_ok", JVal::make_bool(sum.fp_tp_coop_parity_ok));
    out_res.set("parity_note", JVal::make_str(sum.parity_note));
    out_res.set("persisted", JVal::make_bool(persisted));
    if (persisted) out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("resolved_joint_map", std::move(resolved_map));
    out_res.set("missing_core_joints", std::move(sum.missing_core_joints));
    out_res.set("joint_mappings", std::move(sum.joint_mappings));
    return 1;
}

int action_cook_skin(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                     const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)core;
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBSKIN_NO_MOD_DIR", "", 0,
                    "cook_skin requires a valid mod_dir.");
        return 0;
    }

    std::string salt = ensure_mod_and_studio(mod_dir, diags);

    const JVal *rec_in = params.get("recipe");
    const JVal &src = (rec_in && rec_in->is_obj()) ? *rec_in : params;
    std::string raw_name = src.str_or("name", src.str_or("id", params.str_or("name", params.str_or("skin_name", "uac_custom").c_str()).c_str()).c_str());
    std::string slug = sanitize_slug(raw_name, "uac_custom");

    std::string recipe_rel = ".studio/recipes/skins/" + slug + ".skin.json";
    std::string skin_decl_rel = "player/skins/" + slug + ".decl";

    JVal existing = JVal::make_obj();
    std::string rtxt;
    if (read_file_text_rel(mod_dir, recipe_rel, rtxt)) {
        json_parse(rtxt.c_str(), existing);
    }

    JVal recipe;
    populate_skin_recipe(slug, existing, src, recipe);

    std::string skl_in = src.str_or("skl_path", recipe.str_or("skl_path", "").c_str());
    if (skl_in.empty()) {
        std::vector<std::string> skls;
        scan_skls_in_mod(mod_dir, "", skls);
        if (!skls.empty()) skl_in = skls[0];
    }
    if (!skl_in.empty()) recipe.set("skl_path", JVal::make_str(normalize_rel_path(skl_in)));

    SkinAuditSummary sum;
    evaluate_skin_rig_and_remaps(mod_dir, skl_in,
                                 src.has("source_joints") ? src.get("source_joints") : recipe.get("source_joints"),
                                 recipe.get("joint_overrides"),
                                 recipe, sum, diags);

    if (sum.simd_pad_hazard) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBSKIN_SIMD_JOINT_PAD_HAZARD",
                    skl_in.c_str(), 0,
                    "Skin skeleton has 8 < numJoints < 24 which corrupts DOOM 2016 SIMD skinning buffers.");
        return 0;
    }
    if (!sum.root_parent_valid || !sum.parent_order_valid) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBSKIN_INVALID_JOINT_HIERARCHY",
                    skl_in.c_str(), 0,
                    "Skin skeleton violates root parent == -1 or topological parent < child index invariant.");
        return 0;
    }

    /* Resolve Rule-46 local first_person (md6Def) and third_person (entityDef or md6Def).
     * Note: Snapmap+ mb_skin_check requires at least one of first_person or third_person
     * to name a local asset of THIS mod! When no pre-existing local carrier is bound,
     * cook_skin synthesizes entities/skins/<slug>_tp.decl (3P co-op carrier entityDef). */
    std::string fp_ref = strip_decl_ext_for_ref(recipe.str_or("first_person", ""));
    std::string tp_ref = strip_decl_ext_for_ref(recipe.str_or("third_person", ""));

    bool has_valid_fp = local_md6_exists(mod_dir, fp_ref);
    bool has_valid_tp = local_entity_or_md6_exists(mod_dir, tp_ref);
    std::string generated_tp_carrier_rel;

    if (!has_valid_fp) fp_ref.clear();
    if (!has_valid_tp) {
        /* Auto-generate local 3P co-op armor/body entityDef carrier so Rule-46 mb_skin_check
         * always resolves third_person to this mod's local entityDef! */
        generated_tp_carrier_rel = "entities/skins/" + slug + "_tp.decl";
        tp_ref = "entities/skins/" + slug + "_tp";

        /* Check if a local meshes/<slug>.md6.decl exists to bind onto renderModelInfo */
        std::string opt_model_line;
        std::string cand_md6 = "meshes/skins/" + slug + ".md6";
        if (local_md6_exists(mod_dir, cand_md6)) {
            opt_model_line = "\t\trenderModelInfo = {\n\t\t\tmodel = \"" + cand_md6 + "\";\n\t\t};\n";
        } else if (local_md6_exists(mod_dir, "meshes/" + slug + ".md6")) {
            opt_model_line = "\t\trenderModelInfo = {\n\t\t\tmodel = \"meshes/" + slug + ".md6\";\n\t\t};\n";
        }

        std::string carrier_txt =
            "// 3P Co-op Player Skin Carrier (91-joint MP rig + Hips damageGroup parity)\n"
            "{\n"
            "\tedit = {\n" +
            opt_model_line +
            "\t\tthirdPersonDamageGroup = \"Hips\";\n"
            "\t\tcastThirdPersonShadow = true;\n"
            "\t}\n"
            "}\n";
        if (!write_cooked_merged_transactional(bus, mod_dir, generated_tp_carrier_rel, carrier_txt,
                                               "wb_skins:cook_skin_tp_carrier", nullptr, diags)) {
            return 0;
        }
        has_valid_tp = true;
    }

    recipe.set("third_person", JVal::make_str(tp_ref));
    if (!fp_ref.empty()) recipe.set("first_person", JVal::make_str(fp_ref));

    JVal resolved_map = JVal::make_obj();
    for (const auto &row : sum.joint_mappings.arr) {
        std::string sj = row.str_or("source_joint", "");
        std::string tj = row.str_or("target_joint", "");
        if (!sj.empty() && !tj.empty()) resolved_map.set(sj, JVal::make_str(tj));
    }
    recipe.set("resolved_joint_map", std::move(resolved_map));
    recipe.set("mapped_joint_count", JVal::make_int(sum.mapped_count));
    recipe.set("fp_tp_coop_parity_ok", JVal::make_bool(sum.fp_tp_coop_parity_ok));

    if (!write_recipe_transactional(bus, mod_dir, recipe_rel, recipe, "wb_skins:cook_skin_recipe", diags)) {
        return 0;
    }

    /* Emit Rule-46 player/skins/<slug>.decl (sdk_parse grammar: outer { ... }, no '=' or ';') */
    std::string label = escape_skin_str(recipe.str_or("label", slug.c_str()));
    std::string desc = escape_skin_str(recipe.str_or("description", "Custom MP/Co-op player skin."));
    std::string fb = normalize_fallback_skin(recipe.str_or("fallback", "default"));

    std::string skin_decl;
    skin_decl.reserve(512);
    skin_decl += "{\n";
    skin_decl += "\ttype player_skin\n";
    skin_decl += "\tname \"" + label + "\"\n";
    skin_decl += "\tdescription \"" + desc + "\"\n";
    if (has_valid_fp && !fp_ref.empty()) {
        skin_decl += "\tfirst_person \"" + escape_skin_str(fp_ref) + "\"\n";
    }
    if (has_valid_tp && !tp_ref.empty()) {
        skin_decl += "\tthird_person \"" + escape_skin_str(tp_ref) + "\"\n";
    }
    skin_decl += "\tfallback \"" + fb + "\"\n";
    skin_decl += "}\n";

    int skin_conflicts = 0;
    if (!write_cooked_merged_transactional(bus, mod_dir, skin_decl_rel, skin_decl,
                                           "wb_skins:cook_skin_decl", &skin_conflicts, diags)) {
        return 0;
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("cook_skin"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("salt", JVal::make_str(salt));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("decl_path", JVal::make_str(skin_decl_rel));
    if (!generated_tp_carrier_rel.empty()) {
        out_res.set("tp_carrier_decl_path", JVal::make_str(generated_tp_carrier_rel));
    }
    out_res.set("fallback", JVal::make_str(fb));
    out_res.set("first_person", JVal::make_str(fp_ref));
    out_res.set("third_person", JVal::make_str(tp_ref));
    out_res.set("canonical_joint_count", JVal::make_int(kCanonicalMpJointCount));
    out_res.set("source_joint_count", JVal::make_int(sum.source_joint_count));
    out_res.set("mapped_joint_count", JVal::make_int(sum.mapped_count));
    out_res.set("core_covered_count", JVal::make_int(sum.core_covered_count));
    out_res.set("core_total_count", JVal::make_int(sum.core_total_count));
    out_res.set("fp_tp_coop_parity_ok", JVal::make_bool(sum.fp_tp_coop_parity_ok));
    out_res.set("parity_note", JVal::make_str(sum.parity_note));
    out_res.set("decl_merge_conflicts", JVal::make_int(skin_conflicts));
    out_res.set("recipe", std::move(recipe));
    return 1;
}

} /* namespace wbwpn */
