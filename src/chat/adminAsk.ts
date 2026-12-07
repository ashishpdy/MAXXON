import { flattenAllProducts, productImages } from "../catalog/registry.js";
import { productHref } from "../nav.js";
import { askCatalogueChat, type ChatTurn } from "./askChat";
import type { AssistantReply, CatalogueHit } from "./types";

const NO_PHOTO = /\b(no|missing|without)\b.{0,24}\b(photo|image|picture)s?\b|\bcoming soon\b/i;
const NO_SPECS = /\b(no|missing|without|empty)\b.{0,24}\bspecs?\b/i;

const CATEGORY_ALIASES: Record<string, string[]> = {
  amplifiers: ["amplifier", "amplifiers", "amp", "amps"],
  microphones: ["microphone", "microphones", "mic", "mics"],
  speakers: ["speaker", "speakers"],
  mixers: ["mixer", "mixers"],
  horns: ["horn", "horns"],
  "pa-systems": ["pa system", "pa systems", "megaphone"],
  stands: ["stand", "stands"],
  useless: ["extras", "spares", "extra", "spare", "upcoming", "diaphragm", "diaphragms"],
};

type CatalogCategory = {
  id: string;
  label?: string;
  catalog?: Record<string, unknown[]>;
};

function askedCategories(message: string): string[] {
  const text = message.toLowerCase();
  return Object.entries(CATEGORY_ALIASES)
    .filter(([, aliases]) => aliases.some((alias) => text.includes(alias)))
    .map(([id]) => id);
}

function toHit(product: Record<string, unknown>, categories: CatalogCategory[]): CatalogueHit | null {
  const slug = String(product.slug || "").trim();
  if (!slug) return null;
  const categoryId = String(product.category || product.categoryId || "");
  const categoryLabel = categories.find((cat) => cat.id === categoryId)?.label || categoryId;
  const images = productImages(product);
  return {
    slug,
    sku: String(product.sku || slug),
    model: String(product.model || product.sku || slug),
    categoryId,
    categoryLabel,
    family: String(product.family || ""),
    image: images[0] || "",
    wattage: String(product.wattage || ""),
    href: productHref(slug),
    score: 0,
    snippet: String(product.description || ""),
  };
}

function staffReply(
  message: string,
  categories: CatalogCategory[]
): AssistantReply | null {
  const missingPhoto = NO_PHOTO.test(message);
  const missingSpecs = NO_SPECS.test(message);
  if (!missingPhoto && !missingSpecs) return null;

  const wanted = new Set(askedCategories(message));
  const matches = flattenAllProducts(categories).filter((product) => {
    const categoryId = String(product.category || "");
    if (wanted.size && !wanted.has(categoryId)) return false;
    if (missingPhoto && productImages(product).length) return false;
    if (missingSpecs) {
      const specs = product.specs && typeof product.specs === "object" ? product.specs : {};
      if (Object.keys(specs).length) return false;
    }
    return true;
  });

  const products = matches
    .map((product) => toHit(product as Record<string, unknown>, categories))
    .filter((hit): hit is CatalogueHit => Boolean(hit))
    .slice(0, 6);

  const what = [missingPhoto ? "no photo" : "", missingSpecs ? "no specs" : ""].filter(Boolean).join(" and ");
  const shown = products.length;
  const text = matches.length
    ? `${matches.length} product${matches.length === 1 ? "" : "s"} with ${what}. Showing ${shown}. Choose one to open it in the editor.`
    : `No products with ${what} match that.`;

  return {
    id: `admin-${Date.now()}`,
    text,
    products,
    tags: [],
  };
}

export async function answerAdminChat({
  message,
  history,
  categories,
  loading,
}: {
  message: string;
  history: ChatTurn[];
  categories: CatalogCategory[];
  loading?: boolean;
}): Promise<AssistantReply> {
  return staffReply(message, categories) || askCatalogueChat({ message, history, categories, loading });
}
