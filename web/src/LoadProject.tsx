import { useState, type FormEvent } from "react";
import { api, type FolderList } from "./api";

/** Lets the user type a folder or pick one. A browser never reveals real paths, so the server lists the folders. */
export function LoadProject({ onLoaded }: { onLoaded: () => void }) {
  const [path, setPath] = useState("");
  const [list, setList] = useState<FolderList | null>(null);
  const [message, setMessage] = useState("");
  const [problem, setProblem] = useState("");
  const [isBusy, setBusy] = useState(false);

  const attempt = async (action: () => Promise<void>) => {
    setBusy(true);
    setProblem("");
    setMessage("");
    try {
      await action();
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const open = (folder: string) => attempt(async () => setList(await api.folders(folder)));

  const load = (folder: string) =>
    attempt(async () => {
      const { name } = await api.load(folder);
      setPath("");
      setList(null);
      setMessage(`${name} is in the list of projects.`);
      onLoaded();
    });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void load(path);
  };

  return (
    <section className="load">
      <h2>Load a project</h2>
      <form onSubmit={submit}>
        <label htmlFor="folder">Folder of the solution on this computer</label>
        <div className="choice">
          <input
            id="folder"
            className="file"
            value={path}
            onChange={(event) => setPath(event.target.value)}
            autoComplete="off"
            spellCheck={false}
          />
          <button type="submit" disabled={isBusy || !path.trim()}>
            Load project
          </button>
          <button type="button" disabled={isBusy} onClick={() => (list ? setList(null) : open(""))}>
            {list ? "Close folders" : "Browse folders"}
          </button>
        </div>
      </form>
      {problem && (
        <p className="notice notice-bad" role="alert">
          {problem}
        </p>
      )}
      <p role="status">{message}</p>
      {list && (
        <div className="folders">
          <header>
            <button disabled={isBusy || !list.parent} onClick={() => open(list.parent!)}>
              Up
            </button>
            <span className="file">{list.path}</span>
            {list.is_project && (
              <button className="primary" disabled={isBusy} onClick={() => load(list.path)}>
                Load this folder
              </button>
            )}
          </header>
          {list.folders.length === 0 && <p className="quiet">No folders in here.</p>}
          <ul>
            {list.folders.map((folder) => (
              <li key={folder.path}>
                <button className="open file" disabled={isBusy} onClick={() => open(folder.path)}>
                  {folder.name}
                </button>
                {folder.is_project && (
                  <button aria-label={`Load ${folder.name}`} disabled={isBusy} onClick={() => load(folder.path)}>
                    Load
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
