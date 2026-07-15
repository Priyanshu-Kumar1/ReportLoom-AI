import { useEffect, useState } from "react";

interface Font {
  family: string;
}

interface Props {
  onFontChange?: (font: string) => void;
  style?: React.CSSProperties;
  className?: string;
}

export default function FontSelector({ onFontChange, style, className }: Props) {
  const [fonts, setFonts] = useState<Font[]>([]);

  useEffect(() => {
    const systemFonts: Font[] = [
      { family: "Arial" },
      { family: "Verdana" },
      { family: "Tahoma" },
      { family: "Trebuchet MS" },
      { family: "Georgia" },
      { family: "Times New Roman" },
      { family: "Courier New" },
      { family: "Impact" },
      { family: "Segoe UI" },
      { family: "Lucida Console" }
    ];

    const webFonts: Font[] = [
      "Roboto", "Open Sans", "Lato", "Montserrat", "Poppins", "Inter", "Merriweather", "Playfair Display",
      "Source Serif 4", "Lora", "Fira Code", "Roboto Mono", "Caveat",
    ].map((family) => ({ family }));

    const fetchFonts = async () => {
      // Without an API key the Google list cannot be fetched: use the built-in lists instead of failing
      if (!process.env.NEXT_PUBLIC_GOOGLE_FONTS_API_KEY) {
        setFonts([...systemFonts, ...webFonts]);
        return;
      }
      try {
        const res = await fetch(
          `https://www.googleapis.com/webfonts/v1/webfonts?key=${process.env.NEXT_PUBLIC_GOOGLE_FONTS_API_KEY}`
        );
        const data = await res.json();
        const googleFonts: Font[] = data.items || [];

        // Merge system + Google fonts
        setFonts([...systemFonts, ...googleFonts]);
      } catch (err) {
        console.error("Failed to fetch fonts:", err);
        // Fallback to system fonts only
        setFonts(systemFonts);
      }
    };

    fetchFonts();
  }, []);

  // The editor loads each font it needs (one stylesheet per font) so several fonts can be used in one document
  const [value, setValue] = useState("Times New Roman");
  const handleFontChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    setValue(e.target.value);
    onFontChange?.(e.target.value);
  };

  return (
    <select
      className={className}
      name="font-selector"
      id="fontSelector"
      title="Font (applies to the selected text)"
      onChange={handleFontChange}
      style={{ ...style, fontFamily: `'${value}', serif` }}
      value={value}
    >
      {fonts.map((font) => (
        <option key={font.family} value={font.family} style={{ fontFamily: `'${font.family}', serif` }}>
          {font.family}
        </option>
      ))}
    </select>
  );
}
