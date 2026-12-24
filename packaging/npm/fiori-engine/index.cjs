const path = require("node:path");
const { generate, TemplateType, OdataVersion } = require("@sap-ux/fiori-elements-writer");

async function main(input) {
  if (input.schema !== 1) throw new Error("Incompatible engine protocol");
  if (input.operation === "create") {
    const editor = await generate(input.output, {
      app: { id: input.id, title: input.entity },
      appOptions: { addAnnotations: true },
      package: { name: input.id },
      service: {
        path: input.uri, metadata: input.metadata,
        version: input.protocol === "V2" ? OdataVersion.v2 : OdataVersion.v4
      },
      ui5: { version: input.ui5, localVersion: input.ui5, ui5Theme: "sap_fiori_3" },
      template: {
        type: TemplateType.ListReportObjectPage,
        settings: { entityConfig: { mainEntityName: input.entity } }
      }
    });
    await new Promise((resolve, reject) => editor.commit(err => err ? reject(err) : resolve()));
    return;
  }
  if (input.operation !== "mock") throw new Error("Unknown operation");
  const express = require("express");
  const MockServer = require("@sap-ux/fe-mockserver-core").default;
  const mock = new MockServer({ services: [{
    urlPath: input.uri.replace(/\/$/, ""), metadataPath: input.metadata,
    mockdataPath: path.join(input.temp, "mockdata"), generateMockData: true,
    resolveExternalServiceReferences: false
  }] });
  await mock.isReady;
  const app = express();
  app.use((req, res, next) => {
    const origin = `http://127.0.0.1:${input.port}`;
    if (req.headers.host !== origin.slice(7) || (req.headers.origin && req.headers.origin !== origin))
      return res.sendStatus(403);
    res.set("Cache-Control", "no-store");
    next();
  });
  app.use(mock.getRouter());
  if (input.resources) app.use("/resources", express.static(input.resources));
  app.use(express.static(input.webapp));
  app.listen(input.port, "127.0.0.1", () => console.log(JSON.stringify({
    mode: "mock", url: `http://127.0.0.1:${input.port}/index.html`
  })));
}

let body = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", chunk => body += chunk);
process.stdin.on("end", () => main(JSON.parse(body)).catch(error => {
  console.error(error.name);
  process.exitCode = 1;
}));
