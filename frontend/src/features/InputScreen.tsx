import {
  ArrowRight,
  FileImage,
  Link2,
  LoaderCircle,
  LockKeyhole,
  UploadCloud,
  X,
} from "lucide-react";
import { ScannerArt } from "@/components/ScannerArt";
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
    <main className="shell home">
      <div className="intro">
        <ScreenTitle>
          See where a <span>QR code leads.</span>
        </ScreenTitle>
        <p>
          Preview a QR code or link before you open it. QRShield shows the address as plain text and
          contacts nobody until you choose which checks to allow.
        </p>
        <ScannerArt />
      </div>
      <form onSubmit={submit} noValidate className="panel scan-card">
        <div className="mb-6">
          <h2>New scan</h2>
        </div>
        {notice && (
          <Message tone="info" className="mb-4">
            {notice}
          </Message>
        )}
        <div
          data-testid="drop-area"
          className={cn("drop", dragging && "dragging", file && "selected")}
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
        >
          {file ? (
            <div className="grid justify-items-center gap-2 min-w-0">
              <FileImage size={32} aria-hidden className="text-ink" />
              <strong className="line-clamp-2 wrap-anywhere">{file.name}</strong>
              <Button variant="text" disabled={busy} onClick={() => choose(null)}>
                <X size={16} aria-hidden />
                Remove image
              </Button>
            </div>
          ) : (
            <>
              <input
                ref={picker}
                id="qr-image"
                type="file"
                accept={TYPES.join(",")}
                className="sr-only"
                aria-describedby="image-help"
                disabled={busy}
                onChange={(event) => choose(event.target.files?.[0] ?? null)}
              />
              <label htmlFor="qr-image">
                <span className="upload-glyph">
                  <UploadCloud size={28} strokeWidth={1.75} aria-hidden />
                </span>
                <strong>{dragging ? "Release to add image" : "Drop a QR image here"}</strong>
                <span className="text-quiet text-sm">
                  <span className="browse">Choose image</span> or paste from clipboard
                </span>
              </label>
              <p id="image-help">PNG, JPEG or WebP · Up to 10 MiB</p>
            </>
          )}
        </div>
        <label htmlFor="address" className="divider">
          Or paste an address
        </label>
        <div className="url-input">
          <Link2 aria-hidden size={21} />
          <input
            id="address"
            type="text"
            inputMode="url"
            autoComplete="off"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            placeholder="https://example.com"
            value={url}
            aria-invalid={message ? true : undefined}
            aria-describedby={message ? "input-problem" : undefined}
            onChange={(event) => {
              edited();
              setUrl(event.target.value);
            }}
          />
        </div>
        {message && (
          <Message tone="error" id="input-problem" className="mt-3">
            {message}
          </Message>
        )}
        <Button type="submit" disabled={busy} className="submit w-full mt-5">
          {busy ? (
            <>
              <LoaderCircle size={19} className="animate-spin" aria-hidden />
              Reading…
            </>
          ) : (
            <>
              Show address <ArrowRight aria-hidden size={19} />
            </>
          )}
        </Button>
        <p className="privacy">
          <LockKeyhole size={14} aria-hidden /> {PRIVACY}
        </p>
      </form>
    </main>
  );
}
