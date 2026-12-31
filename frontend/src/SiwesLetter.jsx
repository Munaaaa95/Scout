import { ButtonLink, Note } from "./ui.jsx";
import UploadedFile, { useUploadedFile } from "./UploadedFile.jsx";

export const useSiwesLetter = () => useUploadedFile("siwes-letter");

export const NoLetterNote = () => (
  <Note><div className="section-head"><div>Have your school's SIWES letter? Add it and Scout attaches it to your SIWES emails. You can also go on without it.</div>
    <ButtonLink href="#/settings">Add my letter</ButtonLink></div></Note>
);

export default function SiwesLetter() {
  return <UploadedFile path="siwes-letter" state={useSiwesLetter()} name="SIWES letter" label="SIWES letter from your school" accept=".pdf,.docx,.png,.jpg,.jpeg"
    hint="The introduction or IT letter your SIWES unit gives you: PDF, Word or a clear photo. Scout attaches it to your SIWES emails. It's kept in Scout and isn't sent to Gemini. If you don't have it yet, add it later." />;
}
