import { go } from "../App.jsx";
import { ButtonLink, Page } from "../ui.jsx";
import UploadCv from "../UploadCv.jsx";

/** Shown in place of a page that can't do anything until there's a CV. */
export default function NeedsCv({ title, what }) {
  return (
    <Page title={title} intro={what}>
      <section className="panel">
        <div><h2>This needs your CV</h2><p className="muted">Add it now, or look around first and come back.</p></div>
        <UploadCv onDone={() => go("profile")} />
        <div className="row"><ButtonLink href="#/jobs">Browse jobs</ButtonLink></div>
      </section>
    </Page>
  );
}
