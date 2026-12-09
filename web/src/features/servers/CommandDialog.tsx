import type { Container } from "../../api/types";
import { CopyButton } from "../../components/CopyButton";
import { ModalHeader } from "../../components/Modal";

/** The docker run command a container was created with, kept on the container itself, so it can be read long after the Add model window is gone. */
export function CommandDialog({ container, onClose }: { container: Container; onClose: () => void }) {
  return (
    <>
      <ModalHeader title={`Command · ${container.name}`} subtitle="What this container was created with." onClose={onClose} />
      <div className="modal-body">
        {container.command ? (
          <>
            <pre className="command wrap" aria-label="Container command" tabIndex={0}>{container.command}</pre>
            <p className="hint dim">Keys and tokens are hidden as ********: Wakeful never keeps them in the command. Copy this as a starting point and put your own in.</p>
          </>
        ) : (
          <p className="dim">This container was made before Wakeful kept its command, so it cannot be shown. Containers created from now on keep theirs.</p>
        )}
      </div>
      <footer className="modal-foot">
        {container.command ? <CopyButton value={container.command} label="command" /> : null}
        <button type="button" className="btn" onClick={onClose}>Close</button>
      </footer>
    </>
  );
}
