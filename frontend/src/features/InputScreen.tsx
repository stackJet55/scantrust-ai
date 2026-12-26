import { ImageUp, X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import type { Problem } from "./useScan";
import { Message } from "@/components/Message";
import { ScreenTitle } from "@/components/ScreenTitle";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const TYPES = ["image/png", "image/jpeg", "image/webp"];
const MAX_BYTES = 10 * 1024 * 1024;

const PRIVACY =
  "Images are deleted right after reading. Closing or refreshing this page deletes your scan.";

/** Quick feedback only. The server checks the file's real content again. */
function rejectFile(file: File) {
  if (file.type && !TYPES.includes(file.type)) return "Choose a PNG, JPEG or WebP image.";
  if (file.size === 0) return "This file is empty. Choose another image.";
  if (file.size > MAX_BYTES) return "This image is larger than 10 MiB. Choose a smaller one.";
  return null;
}

/** The corner square every QR code has. */
function Finder({ className }: { className: string }) {
  return (
    <svg
      aria-hidden
      viewBox="0 0 7 7"
      shapeRendering="crispEdges"
      fill="currentColor"
      className={cn("text-ink pointer-events-none absolute size-[21%]", className)}
    >
      <path d="M0 0h7v7H0zM1 1v5h5V1z" fillRule="evenodd" />
      <path d="M2 2h3v3H2z" />
    </svg>
  );
}

type Props = {
  busy: boolean;
  problem: Problem | null;
  notice: string | null;
  onPreview: (input: { url: string } | { file: File }) => Promise<void>;
  onEdit: () => void;
};

export function InputScreen({ busy, problem, notice, onPreview, onEdit }: Props) {
  const [file, setFile] = useState<File | null>(null);
  const [url, setUrl] = useState("");
  const [local, setLocal] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const picker = useRef<HTMLInputElement>(null);

  const edited = () => {
    setLocal(null);
    onEdit();
  };

  const choose = (next: File | null) => {
    edited();
    if (picker.current) picker.current.value = "";
    const reason = next && rejectFile(next);
    setLocal(reason);
    setFile(reason ? null : next);
  };

  // A copied screenshot can be pasted anywhere on the page.
  const chooseLatest = useRef(choose);
  useEffect(() => {
    chooseLatest.current = choose;
  });
  useEffect(() => {
    const paste = (event: ClipboardEvent) => {
      const image = event.clipboardData?.files[0];
      if (!image) return;
      event.preventDefault();
      chooseLatest.current(image);
    };
    window.addEventListener("paste", paste);
    return () => window.removeEventListener("paste", paste);
  }, []);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const address = url.trim();
    if (file && address) {
      setLocal("Use one at a time. Remove the image or clear the address.");
    } else if (file) {
      // The image is used once. A retry needs a fresh upload (FRD IN-02).
      const image = file;
      await onPreview({ file: image });
      setFile(null);
    } else if (address) {
      await onPreview({ url: address });
    } else {
      setLocal("Add an image or paste an address first.");
    }
  };

  const message = local ?? problem?.message;

  return (
    <main className="on-dark bg-ink grid flex-1 content-start text-white lg:content-center">
      <div className="mx-auto grid w-full max-w-6xl items-center gap-8 px-5 py-8 sm:px-8 lg:grid-cols-[1fr_21rem] lg:gap-20 lg:py-8">
        <div>
          <ScreenTitle className="max-w-[13ch] text-[clamp(2.25rem,6.5vw,5rem)] leading-[1.02] tracking-tight">
            See where a QR code leads before you open it
          </ScreenTitle>
          <p className="mt-5 max-w-[46ch] text-lg text-white/85">
            QRShield reads the code and shows the address as plain text. It contacts nobody until
            you choose which checks to allow.
          </p>
          <p className="mt-3 hidden max-w-[46ch] text-white/85 lg:block">{PRIVACY}</p>
        </div>

        <form onSubmit={submit} noValidate className="grid gap-5">
          {notice && <Message tone="info">{notice}</Message>}
          <div
            data-testid="drop-area"
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget as Node | null))
                setDragging(false);
            }}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              if (event.dataTransfer.files.length > 1) {
                setLocal("Drop one image at a time.");
              } else if (event.dataTransfer.files[0]) {
                choose(event.dataTransfer.files[0]);
              }
            }}
            className={cn(
              "text-ink-deep relative mx-auto grid aspect-square w-full max-w-[17rem] place-items-center bg-white transition-colors lg:max-w-none",
              dragging && "bg-tape",
            )}
          >
            <Finder className="top-[6%] left-[6%]" />
            <Finder className="top-[6%] right-[6%]" />
            <Finder className="bottom-[6%] left-[6%]" />
            <div className="grid max-w-[70%] justify-items-center gap-2 text-center">
              {file ? (
                <>
                  <p className="line-clamp-2 font-bold wrap-anywhere">{file.name}</p>
                  <Button variant="text" onClick={() => choose(null)} disabled={busy}>
                    <X aria-hidden className="size-5" />
                    Remove image
                  </Button>
                </>
              ) : (
                <>
                  <input
                    ref={picker}
                    id="qr-image"
                    type="file"
                    accept={TYPES.join(",")}
                    className="peer sr-only"
                    aria-describedby="image-help"
                    disabled={busy}
                    onChange={(event) => choose(event.target.files?.[0] ?? null)}
                  />
                  <label
                    htmlFor="qr-image"
                    className="bg-ink hover:bg-ink-deep peer-focus-visible:outline-ink inline-flex min-h-12 items-center gap-2 px-4 py-2 font-semibold text-white peer-focus-visible:outline-3 peer-focus-visible:outline-offset-3"
                  >
                    <ImageUp aria-hidden className="size-5" />
                    Choose image
                  </label>
                  <p id="image-help" className="text-quiet text-base leading-snug">
                    or drop or paste one here
                    <br />
                    PNG, JPEG or WebP
                    <br />
                    Up to 10 MiB
                  </p>
                </>
              )}
            </div>
          </div>

          <div>
            <label htmlFor="address" className="mb-1.5 block font-semibold">
              Or paste an address
            </label>
            <input
              id="address"
              type="text"
              inputMode="url"
              autoComplete="off"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              placeholder="https://"
              value={url}
              aria-invalid={message ? true : undefined}
              aria-describedby={message ? "input-problem" : undefined}
              onChange={(event) => {
                edited();
                setUrl(event.target.value);
              }}
              className="text-ink-deep placeholder:text-quiet min-h-12 w-full border-2 border-white bg-white px-3 text-lg"
            />
          </div>
          {message && (
            <Message tone="error" id="input-problem">
              {message}
            </Message>
          )}
          <Button type="submit" variant="bright" disabled={busy} className="text-lg">
            {busy ? "Reading…" : "Show address"}
          </Button>
          <p className="text-white/85 lg:hidden">{PRIVACY}</p>
        </form>
      </div>
    </main>
  );
}
