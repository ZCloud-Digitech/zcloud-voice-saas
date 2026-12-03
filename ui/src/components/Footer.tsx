// Legal links come from env so each deployment points at its own pages; nothing is shown
// for a link that is not configured.
const PRIVACY_URL = process.env.NEXT_PUBLIC_PRIVACY_URL?.trim();
const TERMS_URL = process.env.NEXT_PUBLIC_TERMS_URL?.trim();

export default function Footer() {
  return (
    <footer className="fixed bottom-0 left-0 right-0 bg-background border-t border-border py-4 px-6">
      <div className="flex justify-center items-center gap-6 text-sm text-muted-foreground">
        <span>© {new Date().getFullYear()} ZCloud Digitech · Z Cloud Voice</span>
        {PRIVACY_URL && (
          <>
            <span className="text-border">|</span>
            <a href={PRIVACY_URL} target="_blank" rel="noopener noreferrer" className="hover:text-foreground transition-colors">
              Privacy Policy
            </a>
          </>
        )}
        {TERMS_URL && (
          <>
            <span className="text-border">|</span>
            <a href={TERMS_URL} target="_blank" rel="noopener noreferrer" className="hover:text-foreground transition-colors">
              Terms of Service
            </a>
          </>
        )}
      </div>
    </footer>
  );
}
