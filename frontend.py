import importlib
import json
import os
from pathlib import Path
from html import escape
from urllib.parse import urlparse
import streamlit as st
import auth

st.set_page_config(page_title="The Global Brief", layout="wide")
st.markdown('''<style>
.stApp {background:#160F11;color:#F2E8E8}
.block-container {max-width:1500px;padding-top:2rem}
[data-testid="stHeader"] {background:transparent}
.brand {font-size:clamp(28px,4vw,42px);font-weight:800;letter-spacing:-2px}
.kicker {color:#E88994;font-size:12px;letter-spacing:2px;font-weight:700}
.cover {position:relative;overflow:hidden;aspect-ratio:16/9;background:linear-gradient(135deg,#483036,#24181B);border-radius:6px}
.cover img {position:absolute;width:100%;height:100%;object-fit:cover;inset:0}
.cover:after {content:"";position:absolute;inset:0;background:linear-gradient(transparent 15%,rgba(16,8,12,.94) 100%)}
.cover-title {position:absolute;z-index:1;bottom:0;left:0;right:0;padding:clamp(12px,2vw,28px)}
.cover-title h2 {font-size:clamp(19px,2.5vw,30px);line-height:1.2;color:white;margin:8px 0 0;padding:0}
.cover.lead .cover-title h2 {font-size:clamp(24px,3vw,40px)}
.placeholder {position:absolute;inset:0;display:grid;place-items:center;color:#B09A9E;letter-spacing:4px;font-size:12px}
.cover.lead {aspect-ratio: 16/8;max-height:440px}
.cover.compact {aspect-ratio: 16/7}
.cover.compact .cover-title h2 {font-size:clamp(15px,1.5vw,22px)}
.cover.compact .kicker {font-size:10px}
.summary {color:#D8BFC3;line-height:1.7;margin:12px 0}
.source {display:inline-block;border:1px solid #69404A;border-radius:4px;padding:5px 9px;margin:3px;color:#F2E8E8!important;text-decoration:none;font-size:12px}
.stButton button {background:#963747;color:white;border:1px solid #B75A69;border-radius:5px;width:100%}
.stButton button:hover {background:#B34B5C;color:white}
</style>''', unsafe_allow_html=True)

# Yalnızca web bağlantılarını kabul et
def web_url(value):
    if not isinstance(value, str):
        return ""
    try:
        parsed = urlparse(value)
        return value if parsed.scheme in ('http', 'https') and parsed.netloc else ""
    except ValueError:
        return ""

# Günün JSON'u: önce agent'ın ürettiği dosya aranır, yoksa örnek veriye düşülür.
# Zehra dosya adını/konumunu kesinleştirince sadece aşağıdaki liste güncellenir.
ROOT = Path(__file__).parent
REAL_FILES = [os.getenv('FRONT_PAGE_FILE', ''), 'front_page.json', 'output/front_page.json', 'data/front_page.json']
REQUIRED = ('id', 'category', 'importance', 'headline', 'summary', 'sources')

def valid_story(story):
    """Sözleşmeye uymayan haber arayüzü bozmasın diye atlanır."""
    try:
        return (all(key in story for key in REQUIRED) and story['category'] in CATEGORIES
                and isinstance(story['sources'], list)
                and all({'name', 'country', 'url'} <= set(src) for src in story['sources']))
    except TypeError:
        return False

CATEGORIES = ['World', 'Business', 'Technology', 'Science', 'Health']
real_file = next((ROOT / name for name in REAL_FILES if name and (ROOT / name).is_file()), None)
is_demo = real_file is None
try:
    data = json.loads((real_file or ROOT / 'sample_front_page.json').read_text(encoding='utf-8'))
    all_stories = data['stories']
    stories = [s for s in all_stories if valid_story(s)]
    data['date']
except (OSError, ValueError, KeyError, TypeError):
    st.error('The daily briefing could not be loaded. Please try again later.')
    st.stop()
if not stories:
    st.error('Today\'s briefing is empty or in an unexpected format.')
    st.stop()
skipped = len(all_stories) - len(stories)

# Kullanıcı tercihleri oturum boyunca saklanır
categories = CATEGORIES
source_countries = {source['name']: source['country'] for story in stories for source in story['sources']}
source_names = sorted(source_countries)
if 'preferred_categories' not in st.session_state:
    st.session_state.preferred_categories = categories.copy()
if 'preferred_sources' not in st.session_state:
    st.session_state.preferred_sources = source_names.copy()

# Giriş yapılmışsa kayıtlı tercihler oturum başına bir kez yüklenir
def apply_saved_preferences():
    user = auth.current_user()
    if not user or st.session_state.get('prefs_loaded_for') == user['id']:
        return
    st.session_state.prefs_loaded_for = user['id']
    try:
        saved = auth.load_preferences()
    except Exception:
        st.session_state.prefs_error = True
        return
    if saved:
        # Bugünün verisinde olmayan eski seçimleri ele
        cats = [c for c in saved['categories'] if c in categories]
        srcs = [s for s in saved['sources'] if s in source_names]
        if cats and srcs:
            st.session_state.preferred_categories = cats
            st.session_state.preferred_sources = srcs

apply_saved_preferences()

def persist_preferences(reset=False):
    """Giriş yapılmışsa tercihleri Supabase'e kaydeder; hata olursa kullanıcıya bildirir."""
    if not auth.current_user():
        return
    try:
        if reset:
            auth.delete_preferences()
        else:
            auth.save_preferences(st.session_state.preferred_categories, st.session_state.preferred_sources)
    except Exception:
        st.session_state.prefs_error = True

@st.dialog('Account')
def account_dialog():
    user = auth.current_user()
    if user:
        st.write(f"Signed in as **{user['email']}**")
        st.caption('Your categories and sources are saved to your account.')
        if st.button('Log out', use_container_width=True):
            auth.sign_out()
            st.session_state.pop('prefs_loaded_for', None)
            st.session_state.preferred_categories = categories.copy()
            st.session_state.preferred_sources = source_names.copy()
            st.session_state.pop('category_navigation', None)
            st.rerun()
        return
    login_tab, signup_tab = st.tabs(['Log in', 'Sign up'])
    with login_tab:
        with st.form('login_form'):
            email = st.text_input('Email')
            password = st.text_input('Password', type='password')
            if st.form_submit_button('Log in', use_container_width=True):
                try:
                    auth.sign_in(email.strip(), password)
                    st.rerun()
                except Exception:
                    st.error('Could not log in. Check your email and password.')
    with signup_tab:
        with st.form('signup_form'):
            email = st.text_input('Email', key='signup_email')
            password = st.text_input('Password (at least 6 characters)', type='password', key='signup_password')
            if st.form_submit_button('Create account', use_container_width=True):
                if not email.strip() or len(password) < 6:
                    st.warning('Enter an email and a password of at least 6 characters.')
                else:
                    try:
                        if auth.sign_up(email.strip(), password) == 'signed_in':
                            st.rerun()
                        else:
                            st.success('Account created. Check your email to confirm it, then log in.')
                    except Exception:
                        st.error('Could not create the account. This email may already be registered.')

@st.dialog('Customize your briefing', width='large')
def customize_dialog():
    st.caption('Your interests. Your sources. Your perspective.')
    with st.form('preferences'):
        chosen_categories = st.multiselect('Select your interests', categories, default=st.session_state.preferred_categories)
        chosen_sources = st.multiselect('Preferred news sources', source_names, default=st.session_state.preferred_sources, format_func=lambda name: f'{name} · {source_countries[name]}')
        st.caption('Categories filter your briefing. Preferred sources will be used for AI comparisons. All original sources remain visible.')
        save, reset = st.columns(2)
        with save:
            submitted = st.form_submit_button('Save preferences', use_container_width=True)
        with reset:
            reset_clicked = st.form_submit_button('Reset preferences', use_container_width=True)
    if reset_clicked:
        st.session_state.preferred_categories = categories.copy()
        st.session_state.preferred_sources = source_names.copy()
        st.session_state.pop('category_navigation', None)
        persist_preferences(reset=True)
        st.rerun()
    if submitted:
        if not chosen_categories or not chosen_sources:
            st.warning('Select at least one category and one source.')
        else:
            st.session_state.preferred_categories = chosen_categories
            st.session_state.preferred_sources = chosen_sources
            st.session_state.pop('category_navigation', None)
            persist_preferences()
            st.rerun()

# Karşılaştırma fonksiyonu Zehra'nın tarafında: compare(story_id, kaynak listesi) -> {"story_id", "views": [{"source", "view"}]}
# Modül ve fonksiyon adı kesinleşince sadece bu iki satır değişir.
COMPARE_MODULE = os.getenv('COMPARE_MODULE', 'agent')
COMPARE_FUNC = 'compare'

def compare_function():
    """Karşılaştırma fonksiyonunu döndürür; henüz yazılmamışsa ya da yüklenemiyorsa None."""
    try:
        return getattr(importlib.import_module(COMPARE_MODULE), COMPARE_FUNC, None)
    except Exception:
        return None

@st.cache_data(show_spinner=False, max_entries=200)
def run_comparison(story_id, source_names):
    """Sonuç kaynak listesine göre önbelleğe alınır (aynı haber + aynı kaynaklar tekrar çalışmaz). Hata önbelleğe girmez."""
    result = compare_function()(story_id, list(source_names))
    views = {v['source']: v['view'] for v in result['views'] if v.get('view')}
    return views

@st.dialog('Compare perspectives', width='large')
def compare_dialog(story):
    st.caption(f"{story['category'].upper()} · MEDIA COMPARISON")
    st.subheader(story['headline'])
    st.write(story['summary'])
    eligible = [source for source in story['sources']
                if source['name'] in st.session_state.preferred_sources]
    if not eligible:
        st.warning('None of your preferred sources cover this story. Change your preferences in Customize.')
    else:
        st.caption(f'{len(eligible)} selected sources covering this story')
        views, failed = None, False
        if compare_function() is None:
            st.info('Demo comparison screen. AI analysis is not connected yet. No editorial conclusions have been generated.')
        else:
            try:
                with st.spinner('Comparing coverage. This can take up to 30 seconds...'):
                    views = run_comparison(story['id'], tuple(sorted(source['name'] for source in eligible)))
            except Exception:
                failed = True
                st.error('The comparison could not be generated right now. Please try again.')
                st.button('Try again', key='retry_comparison')
            else:
                st.caption('AI-generated comparison based on the full text of each article.')
        if len(eligible) == 1:
            st.caption('Only one preferred source covers this story. Select more sources to compare coverage.')
        for source in eligible:
            with st.container(border=True):
                st.markdown(f'<div class="kicker">{escape(source["country"])}</div>', unsafe_allow_html=True)
                st.subheader(source['name'])
                st.caption('EDITORIAL PERSPECTIVE')
                if views is not None:
                    st.write(views.get(source['name']) or 'No analysis was returned for this source.')
                elif failed:
                    st.write('Analysis unavailable.')
                else:
                    st.write('Analysis pending agent integration.')
                url = web_url(source.get('url'))
                if url:
                    st.link_button('Open source article ↗', url)
        if is_demo:
            st.caption('Source links in the sample edition are demonstration links.')
    if st.button('Back to briefing', key='close_comparison'):
        st.rerun()

brand, customize, account = st.columns([7, 1.3, 1.3], vertical_alignment='center')
with brand:
    st.markdown('<div class="kicker">NEWS WITHOUT BORDERS</div><div class="brand">GLOBAL BRIEF.</div>', unsafe_allow_html=True)
    st.caption(f"Daily edition · {data['date']}" + (' · Demo news data' if is_demo else ''))
with customize:
    if st.button('Customize', use_container_width=True):
        customize_dialog()
with account:
    user = auth.current_user()
    if st.button('Account' if not user else 'Signed in', use_container_width=True):
        if auth.auth_enabled():
            account_dialog()
        else:
            st.info('Accounts are not configured. Preferences are kept for this session only.')
if st.session_state.pop('prefs_error', False):
    st.warning('Your preferences could not be synced with your account. They still work for this session.')
st.divider()
visible_categories = [c for c in categories if c in st.session_state.preferred_categories]
selected = st.segmented_control('Category', ['Top Stories'] + visible_categories, default='Top Stories', key='category_navigation', label_visibility='collapsed') or 'Top Stories'
preview = st.toggle('Show illustrative demo photos', value=True) if is_demo else False
if skipped:
    st.caption(f'{skipped} stories were skipped because their data was incomplete.')
filtered = sorted([s for s in stories if s['category'] in visible_categories and (selected == 'Top Stories' or s['category'] == selected)], key=lambda s: s['importance'], reverse=True)
st.header("Today's briefing" if selected == 'Top Stories' else selected)
st.caption(f"{len(filtered)} stories · {len(st.session_state.preferred_sources)} preferred sources")

# Temsili fotoğraflar gerçek haber fotoğrafı olarak sunulmaz.
DEMO_PHOTOS = {
    'World': 'photo-1529107386315-e1a2ed48a620',
    'Business': 'photo-1611974789855-9c2a0a7236a3',
    'Technology': 'photo-1518770660439-4636190af475',
    'Science': 'photo-1532094349884-543bc11b234d',
    'Health': 'photo-1576091160399-112ba8d25d1d',
}

def render_story(story, lead=False, compact=False):
    image = web_url(story.get('image_url'))
    credit = story.get('image_source') or 'News source'
    credit_url = web_url(story.get('image_source_url'))
    demo = not image and preview and story['category'] in DEMO_PHOTOS
    if demo:
        image = 'https://images.unsplash.com/' + DEMO_PHOTOS[story['category']] + '?auto=format&fit=crop&w=1200&q=80'
    # Görsel yoksa veya yüklenemezse nötr arka plan kalır.
    photo = f'<img src="{escape(image, quote=True)}" alt="" loading="lazy">' if image else ''
    with st.container(border=True):
        st.markdown(f'''<div class="cover {'lead' if lead else 'compact' if compact else ''}"><div class="placeholder">GLOBAL BRIEF / {escape(story['category'].upper())}</div>{photo}<div class="cover-title"><div class="kicker">{escape(story['category'].upper())} · PRIORITY {int(story['importance'])}/5</div><h2>{escape(story['headline'])}</h2></div></div>''', unsafe_allow_html=True)
        if demo:
            st.caption('Illustrative demo photo · Unsplash · Not from this story')
        elif image:
            if credit_url:
                st.markdown(f'<small>Photo: <a href="{escape(credit_url, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(str(credit))}</a></small>', unsafe_allow_html=True)
            else:
                st.caption(f'Photo: {credit}')
        else:
            st.caption('No source photo available')
        st.markdown(f'<div class="summary">{escape(story["summary"])}</div>', unsafe_allow_html=True)
        tags = []
        for source in story['sources']:
            name = escape(source['name'])
            country = escape(source['country'])
            url = web_url(source['url'])
            label = f'{name} · {country}'
            tags.append(f'<a class="source" href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{label}</a>' if url else f'<span class="source">{label}</span>')
        st.markdown(''.join(tags), unsafe_allow_html=True)
        st.caption(f"{len(story['sources'])} international sources")
        if st.button('Compare perspectives', key=f"compare_{story['id']}"):
            compare_dialog(story)


if filtered:
    if len(filtered) >= 3:
        main, side = st.columns([2, 1])
        with main:
            render_story(filtered[0], lead=True)
        with side:
            for story in filtered[1:3]:
                render_story(story, compact=True)
        remaining = filtered[3:]
    else:
        render_story(filtered[0], lead=True)
        remaining = filtered[1:]
    if remaining:
        st.subheader('More stories')
    for i in range(0, len(remaining), 3):
        columns = st.columns(3)
        for column, story in zip(columns, remaining[i:i+3]):
            with column:
                render_story(story)
else:
    st.info('No stories available in this category.')
st.divider()
st.caption('THE GLOBAL BRIEF · BEYOND THE HEADLINES')
