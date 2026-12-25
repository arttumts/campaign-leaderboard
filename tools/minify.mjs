// Writes index.html without comments and extra spaces: node tools/minify.mjs <in> <out>. Names and logic stay as they are.
// Used by .github/build-site.sh; needs esbuild (npm).
import {readFileSync, writeFileSync} from "node:fs";
import {createRequire} from "node:module";
const {transformSync} = createRequire(process.cwd() + "/")("esbuild");
const [src, out] = process.argv.slice(2), html = readFileSync(src, "utf8");
const part = (tag, loader) => (m, code) => `<${tag}>${transformSync(code, {loader, minifyWhitespace: true, charset: "utf8"}).code}</${tag}>`;
const min = html.replace(/<style>([\s\S]*?)<\/style>/g, part("style", "css")).replace(/<script>([\s\S]*?)<\/script>/g, part("script", "js"));
if (min.length < html.length / 2) throw new Error("too short, something went wrong");
writeFileSync(out, min);
console.log(`index.html: ${html.length} -> ${min.length} characters`);
