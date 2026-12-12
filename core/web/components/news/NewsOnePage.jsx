// Owner 12 Dec 2026 ("multiple tabs inside News make no sense: put them all in one page"): India stories, the Drishti labels,
// the market mood (Insights, T-3747) and World stories as sections of one page with a jump bar; each section is the board it
// was as a tab. The old ?tab= addresses open the same page. The one reasoned exception to "one card grid per page"
// (tests/t2507-one-card-flow.test.js): the owner asked for these boards stacked.
import NewsBoard from '@/components/news/NewsBoard';
import InsightsView from '@/components/mood/InsightsView';
import DrishtiView from '@/components/news/DrishtiView';
import own from '@/components/news/News.module.css';

// owner 12 Dec 2026: Drishti first (the paid, labelled news), then India, the market mood and the world
const SECTIONS = [['drishti', 'Drishti'], ['india', 'India'], ['insights', 'Insights'], ['world', 'World']];

export default function NewsOnePage({symbol = ''}) {
  return (
    <main className={own.sections} data-page="news">
      <h1 className="ui-sr">News</h1>
      <nav className={own.jump} aria-label="News sections">
        {SECTIONS.map(([id, label]) => <a key={id} href={`#news-${id}`}>{label}</a>)}
      </nav>
      <section id="news-drishti" aria-label="News · Drishti"><DrishtiView /></section>
      <section id="news-india" aria-label="News · India"><NewsBoard tab="india" symbol={symbol} embedded /></section>
      <section id="news-insights" aria-label="News · Insights"><InsightsView /></section>
      <section id="news-world" aria-label="News · World"><NewsBoard tab="world" embedded /></section>
    </main>
  );
}
