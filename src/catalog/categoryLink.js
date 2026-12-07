const PUBLIC_HASH = {
  useless: "extras",
};

const HASH_TO_ID = {
  extras: "useless",
  useless: "useless",
};

export function categoryHash(id) {
  return PUBLIC_HASH[id] || id || "";
}

export function categoryIdFromHash(hash) {
  return HASH_TO_ID[hash] || hash || "";
}
