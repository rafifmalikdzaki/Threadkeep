import variant from "@jitl/quickjs-wasmfile-release-sync";
import {
  newQuickJSWASMModuleFromVariant,
  Scope,
  type QuickJSHandle,
} from "quickjs-emscripten-core";
import { limits } from "./contract";
import { GuestError, serve } from "./worker";

// This bootstrap executes inside QuickJS. Bind intrinsics before guest code
// runs, serialize inside its heap, and expose only a string sink. Never use
// browser eval or pass DOM, network, module loader or Tauri capabilities.
const bootstrap = `(function(write, input) {
  const encode = JSON.stringify, text = String;
  const replacer = (_, item) => typeof item === "bigint" ||
    (typeof item === "number" && !Number.isFinite(item)) ? text(item) : item;
  const log = (...values) => write(values.map(item =>
    typeof item === "string" ? item : encode(item, replacer) ?? text(item)
  ).join(" ") + "\\n");
  globalThis.data = JSON.parse(input);
  globalThis.console = Object.freeze({log,info:log,warn:log,error:log,debug:log});
  globalThis.print = log;
  const isPromise = Promise;
  return (value, failed) => {
    if (failed) return text(value) + (value?.stack ? "\\n" + text(value.stack) : "");
    if (value instanceof isPromise) throw new TypeError("Return a synchronous result.");
    return encode(value, replacer);
  };
})`;

serve(async (script, { ready, print }) => {
  const engine = await newQuickJSWASMModuleFromVariant(variant);
  return Scope.withScope((scope) => {
    const vm = scope.manage(engine.newContext());
    vm.runtime.setMemoryLimit(limits.memory);
    vm.runtime.setMaxStackSize(512 * 1024);
    const sink = scope.manage(
      vm.newFunction("write", (chunk) => {
        if (chunk && vm.typeof(chunk) === "string") print(vm.getString(chunk));
      }),
    );
    const start = scope.manage(
      vm.unwrapResult(vm.evalCode(bootstrap, "setup.js")),
    );
    const input = scope.manage(vm.newString(script.input));
    const toText = scope.manage(
      vm.unwrapResult(vm.callFunction(start, vm.undefined, sink, input)),
    );

    let interrupted = false;
    function take(result: ReturnType<typeof vm.evalCode>): QuickJSHandle {
      if (!result.error) return scope.manage(result.value);
      const error = scope.manage(result.error);
      // A thrown value can itself have broken getters or coercion.
      const detail = scope.manage(
        vm.callFunction(toText, vm.undefined, error, vm.true),
      );
      const message =
        !detail.error && vm.typeof(detail.value) === "string"
          ? vm.getString(detail.value).slice(0, 4000)
          : "QuickJS could not format this exception.";
      const line = Number(message.match(/main\.js:(\d+)/)?.[1]) || undefined;
      throw new GuestError(
        message,
        line,
        interrupted
          ? "timeout"
          : /^InternalError: out of memory(\n|$)/.test(message)
            ? "limit"
            : "failed",
      );
    }
    ready();
    const deadline = performance.now() + limits.executionMs;
    vm.runtime.setInterruptHandler(() => {
      interrupted = performance.now() >= deadline;
      return interrupted;
    });
    const result = take(
      vm.evalCode(script.source, "main.js", { type: "global" }),
    );
    if (vm.typeof(result) === "undefined") return undefined;
    const value = take(vm.callFunction(toText, vm.undefined, result, vm.false));
    if (vm.typeof(value) !== "string")
      throw new GuestError("Return a value that can be displayed as JSON.");
    return vm.getString(value);
  });
});
