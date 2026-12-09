import { readFileSync, writeFileSync, readdirSync } from "node:fs";
import path from "node:path";
const lock = JSON.parse(readFileSync("package-lock.json", "utf8"));
const notices = [];
for (const [dir, pkg] of Object.entries(lock.packages)) {
  if (!dir || pkg.dev) continue;
  const files = readdirSync(dir).filter((f) =>
    /^(license|notice|copying)/i.test(f),
  );
  const texts = files.map((f) => readFileSync(path.join(dir, f), "utf8"));
  if (!texts.length && dir.endsWith("/murmurhash-js")) {
    texts.push(
      readFileSync(path.join(dir, "README.md"), "utf8").split(
        "## License (MIT)",
      )[1],
    );
  }
  if (!texts.length) throw Error("Review redistribution notices for " + dir);
  notices.push(
    [dir + " " + pkg.version + " (" + pkg.license + ")", ...texts].join("\n"),
  );
}
writeFileSync("dist/THIRD-PARTY-NOTICES.txt", notices.join("\n\n"));
