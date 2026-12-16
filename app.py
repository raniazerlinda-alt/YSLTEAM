import os
import re
from flask import Flask, render_template, request, redirect, url_for, flash, session
from werkzeug.security import check_password_hash
import mysql.connector

app = Flask(__name__, template_folder='templates', static_folder='static')
app.secret_key = os.getenv('SECRET_KEY', 'yslteam-secret-key-2026')


def is_admin():
    return str(session.get('role', '')).strip().upper() in ['HC ADMIN', 'ADMIN', 'STAF HCD', 'HCD']


def get_db_connection():
    try:
        conn = mysql.connector.connect(
            host=os.getenv('MYSQLHOST', 'metro.proxy.rlwy.net'),
            user=os.getenv('MYSQLUSER', 'root'),
            password=os.getenv('MYSQLPASSWORD', 'zcpfSAJevVOUTOlxEVSXPFnUJyoQgmkW'),
            database=os.getenv('MYSQLDATABASE', 'railway'),
            port=int(os.getenv('MYSQLPORT', 25400)),
            connection_timeout=5
        )
        return conn
    except Exception as e:
        print(f"Database error: {e}")
        return None


def _add_column_if_missing(cursor, table_name, column_def):
    try:
        cursor.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_def}")
    except Exception:
        pass


def init_tables(conn):
    """Memastikan tabel master_repository, feedback_training, training_history, eki_evaluations, & kolom tambahan siap"""
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS master_repository (
            id INT AUTO_INCREMENT PRIMARY KEY,
            kode_training VARCHAR(50) UNIQUE NOT NULL,
            nama_training VARCHAR(255) NOT NULL,
            fungsi VARCHAR(100) DEFAULT '-',
            id_fungsi VARCHAR(50) DEFAULT '-',
            level_posisi VARCHAR(50) DEFAULT '-',
            id_level_posisi VARCHAR(50) DEFAULT '-',
            level_training VARCHAR(50) DEFAULT '-',
            id_level_training VARCHAR(50) DEFAULT '-',
            competency VARCHAR(150) DEFAULT '-',
            id_competency_level VARCHAR(50) DEFAULT '-',
            penyelenggara VARCHAR(120) DEFAULT '-',
            lokasi VARCHAR(120) DEFAULT '-'
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS feedback_training (
            id INT AUTO_INCREMENT PRIMARY KEY,
            training_id INT NOT NULL,
            kode_training VARCHAR(50),
            nama_training VARCHAR(255),
            batch VARCHAR(50),
            nama_peserta VARCHAR(100),
            rating INT DEFAULT 5,
            materi_rating INT DEFAULT 5,
            fasilitas_rating INT DEFAULT 5,
            komentar TEXT,
            tanggal_submit TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS training_history (
            id INT AUTO_INCREMENT PRIMARY KEY,
            source_training_id INT NULL,
            owner_username VARCHAR(100) DEFAULT '',
            nrp VARCHAR(50) DEFAULT '',
            nama VARCHAR(150) DEFAULT '',
            fungsi VARCHAR(120) DEFAULT '-',
            penyelenggara VARCHAR(120) DEFAULT '-',
            lokasi VARCHAR(120) DEFAULT '-',
            pelatihan VARCHAR(255) DEFAULT '-',
            batch VARCHAR(50) DEFAULT '-',
            tanggal_selesai VARCHAR(50) DEFAULT '-',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS eki_evaluations (
            id INT AUTO_INCREMENT PRIMARY KEY,
            nrp VARCHAR(50) DEFAULT '',
            nama VARCHAR(150) DEFAULT '',
            fungsi VARCHAR(120) DEFAULT '-',
            periode VARCHAR(50) DEFAULT '2026',
            indikator_eki VARCHAR(255) DEFAULT '-',
            capaian_predikat VARCHAR(100) DEFAULT 'On Track',
            rekomendasi_training VARCHAR(255) DEFAULT '-',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    _add_column_if_missing(cursor, "master_repository", "penyelenggara VARCHAR(120) DEFAULT '-'")
    _add_column_if_missing(cursor, "master_repository", "lokasi VARCHAR(120) DEFAULT '-'")
    _add_column_if_missing(cursor, "list_training", "biaya DECIMAL(15,2) DEFAULT 0.00")
    _add_column_if_missing(cursor, "list_training", "penyelenggara VARCHAR(120) DEFAULT '-'")
    _add_column_if_missing(cursor, "list_training", "lokasi VARCHAR(120) DEFAULT '-'")
    _add_column_if_missing(cursor, "training_history", "owner_username VARCHAR(100) DEFAULT ''")
    conn.commit()
    cursor.close()


def sync_completed_trainings_to_history(conn):
    """Menyinkronkan data training yang sudah selesai ke tabel history."""
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT * FROM list_training
            WHERE LOWER(TRIM(COALESCE(STATUS_COE, ''))) IN ('selesai', 'completed', 'done', 'terlaksana')
               OR (realisasi_selesai IS NOT NULL AND TRIM(realisasi_selesai) != '' AND TRIM(realisasi_selesai) != '-')
               OR (realisasi_mulai IS NOT NULL AND TRIM(realisasi_mulai) != '' AND TRIM(realisasi_mulai) != '-' AND LOWER(TRIM(COALESCE(status_planning, ''))) = 'sesuai')
            ORDER BY id DESC
        """)
        completed_rows = cursor.fetchall()

        for row in completed_rows:
            training_id = row.get('id')
            cursor.execute("SELECT id FROM training_history WHERE source_training_id = %s LIMIT 1", (training_id,))
            if cursor.fetchone():
                continue

            fungsi_val = row.get('fungsi') or '-'
            penyelenggara_val = row.get('penyelenggara') or '-'
            lokasi_val = row.get('lokasi') or '-'
            pelatihan_val = row.get('nama_training') or row.get('nama') or row.get('kode_training') or '-'
            batch_val = row.get('BATCH') or '-'
            tgl_selesai_val = row.get('realisasi_selesai') or row.get('rencana_selesai') or '-'

            cursor.execute("""
                INSERT INTO training_history
                (source_training_id, owner_username, nrp, nama, fungsi, penyelenggara, lokasi, pelatihan, batch, tanggal_selesai)
                VALUES (%s, '', '', '', %s, %s, %s, %s, %s, %s)
            """, (training_id, fungsi_val, penyelenggara_val, lokasi_val, pelatihan_val, batch_val, tgl_selesai_val))

        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"Error syncing history: {e}")
    finally:
        cursor.close()


def _get_current_user_identity():
    username = str(session.get('username', '')).strip()
    display_name = str(session.get('user_name', username)).strip()
    nrp_session = str(session.get('nrp', '')).strip()

    conn = get_db_connection()
    if conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM users WHERE LOWER(TRIM(username)) = LOWER(%s) LIMIT 1", (username,))
            user_row = cursor.fetchone()
            if user_row:
                if not nrp_session and user_row.get('nrp'):
                    nrp_session = str(user_row.get('nrp')).strip()
                if user_row.get('nama') and username.lower() != 'haikal':
                    display_name = str(user_row.get('nama')).strip()
        except Exception:
            pass
        finally:
            cursor.close()
            conn.close()

    tokens = set()
    for val in [username, display_name, nrp_session]:
        clean = val.strip().lower()
        if clean:
            tokens.add(clean)
            first_word = clean.split()[0]
            if len(first_word) >= 3:
                tokens.add(first_word)

    return {
        'username': username,
        'display_name': display_name or username,
        'nrp': nrp_session,
        'tokens': tokens
    }


def _row_belongs_to_user(row, identity):
    owner = str(row.get('owner_username') or '').strip().lower()
    nrp = str(row.get('nrp') or '').strip().lower()
    nama = str(row.get('nama') or '').strip().lower()

    if owner and owner in identity['tokens']:
        return True
    if nrp and nrp in identity['tokens']:
        return True
    if nama and (nama in identity['tokens'] or any(tok and tok in nama.split() for tok in identity['tokens'])):
        return True
    return False


def _extract_year_month(row):
    """Mengambil (tahun_str, bulan_int_1_sampai_12) dari kolom tanggal pada list_training."""
    candidates = [
        str(row.get('realisasi_mulai') or '').strip(),
        str(row.get('rencana_mulai') or '').strip(),
        str(row.get('realisasi_selesai') or '').strip(),
        str(row.get('rencana_selesai') or '').strip(),
    ]
    month_map = {
        'jan': 1, 'january': 1, 'januari': 1,
        'feb': 2, 'february': 2, 'februari': 2,
        'mar': 3, 'march': 3, 'maret': 3,
        'apr': 4, 'april': 4,
        'may': 5, 'mei': 5,
        'jun': 6, 'june': 6, 'juni': 6,
        'jul': 7, 'july': 7, 'juli': 7,
        'aug': 8, 'august': 8, 'agustus': 8, 'agu': 8,
        'sep': 9, 'sept': 9, 'september': 9,
        'oct': 10, 'october': 10, 'oktober': 10, 'okt': 10,
        'nov': 11, 'november': 11,
        'dec': 12, 'december': 12, 'desember': 12, 'des': 12,
    }

    for raw in candidates:
        if not raw or raw == '-':
            continue

        m_iso = re.search(r'\b(20\d{2})[-/](0?[1-9]|1[0-2])(?:[-/]\d{1,2})?\b', raw)
        if m_iso:
            return m_iso.group(1), int(m_iso.group(2))

        m_dmy = re.search(r'\b\d{1,2}[-/](0?[1-9]|1[0-2])[-/](20\d{2})\b', raw)
        if m_dmy:
            return m_dmy.group(2), int(m_dmy.group(1))

        m_yr = re.search(r'\b(20\d{2})\b', raw)
        if m_yr:
            yr = m_yr.group(1)
            lower_raw = raw.lower()
            for k, m_val in month_map.items():
                if re.search(r'\b' + re.escape(k) + r'\b', lower_raw):
                    return yr, m_val
            return yr, None

    return None, None


@app.route('/', methods=['GET', 'POST'])
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        selected_role = request.form.get('role', 'user').strip().lower()

        conn = get_db_connection()
        if conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT * FROM users WHERE username = %s", (username,))
            user = cursor.fetchone()
            cursor.close()
            conn.close()

            if user:
                stored_pwd = str(user.get('password', ''))
                db_role = str(user.get('role', '')).strip().lower()

                if stored_pwd.startswith(('pbkdf2:', 'scrypt:')):
                    pwd_ok = check_password_hash(stored_pwd, password)
                else:
                    pwd_ok = (stored_pwd == password and stored_pwd != '')

                want_admin = selected_role in ['hc admin', 'staf hcd', 'admin', 'hcd']
                is_admin_db = db_role in ['hc admin', 'staf hcd', 'admin', 'hcd']

                if pwd_ok:
                    if want_admin != is_admin_db:
                        flash('Role yang dipilih tidak sesuai dengan hak akses akun ini!', 'danger')
                        return render_template('login.html')

                    session.clear()
                    session['user_id'] = user.get('id')
                    session['username'] = user.get('username')
                    session['user_name'] = "Haikal Kent" if username.lower() == 'haikal' else (user.get('nama') or user.get('username'))
                    session['nrp'] = str(user.get('nrp') or '').strip()
                    session['role'] = 'HC ADMIN' if is_admin_db else 'USER'
                    return redirect(url_for('home'))

        flash('Invalid Username or Password', 'danger')

    return render_template('login.html')


@app.route('/home')
def home():
    if 'username' not in session:
        return redirect(url_for('login'))
    return render_template('home.html', username=session.get('user_name', 'Haikal Kent'))


@app.route('/dashboard')
def dashboard():
    if 'username' not in session:
        return redirect(url_for('login'))

    trainings = []
    repositories = []
    feedbacks = []
    conn = get_db_connection()
    if conn:
        init_tables(conn)
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM list_training ORDER BY id DESC")
            trainings = cursor.fetchall()

            cursor.execute("SELECT * FROM master_repository ORDER BY kode_training ASC")
            repositories = cursor.fetchall()

            cursor.execute("SELECT * FROM feedback_training ORDER BY id DESC")
            feedbacks = cursor.fetchall()
        except Exception as e:
            print(f"Error fetching data: {e}")
        finally:
            cursor.close()
            conn.close()

    return render_template(
        'dashboard.html',
        username=session.get('user_name', 'Haikal Kent'),
        trainings=trainings,
        repositories=repositories,
        feedbacks=feedbacks
    )


@app.route('/submit_feedback', methods=['POST'])
def submit_feedback():
    if 'username' not in session:
        return redirect(url_for('login'))

    training_id = request.form.get('training_id')
    kode_training = request.form.get('kode_training')
    nama_training = request.form.get('nama_training')
    batch = request.form.get('batch')
    nama_peserta = request.form.get('nama_peserta', session.get('user_name', 'Haikal Kent'))
    rating = request.form.get('rating', 5)
    materi_rating = request.form.get('materi_rating', 5)
    fasilitas_rating = request.form.get('fasilitas_rating', 5)
    komentar = request.form.get('komentar', '')

    conn = get_db_connection()
    if conn:
        init_tables(conn)
        cursor = conn.cursor()
        try:
            sql = """
                INSERT INTO feedback_training
                (training_id, kode_training, nama_training, batch, nama_peserta, rating, materi_rating, fasilitas_rating, komentar)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """
            cursor.execute(
                sql,
                (training_id, kode_training, nama_training, batch, nama_peserta, rating, materi_rating, fasilitas_rating, komentar)
            )
            conn.commit()
            flash('Terima kasih! Feedback training berhasil dikirim.', 'success')
        except Exception as e:
            conn.rollback()
            flash(f'Gagal mengirim feedback: {str(e)}', 'danger')
        finally:
            cursor.close()
            conn.close()

    return redirect(url_for('dashboard'))


@app.route('/repository')
def repository():
    if 'username' not in session:
        return redirect(url_for('login'))

    repositories = []
    conn = get_db_connection()
    if conn:
        init_tables(conn)
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM master_repository ORDER BY id DESC")
            repositories = cursor.fetchall()
        except Exception as e:
            print(f"Error fetching repository: {e}")
        finally:
            cursor.close()
            conn.close()

    return render_template('repository.html', username=session.get('user_name', 'Haikal Kent'), repositories=repositories)


@app.route('/add_master_repository', methods=['POST'])
def add_master_repository():
    if 'username' not in session or not is_admin():
        flash('Akses ditolak! Hanya Admin yang dapat menambah Master Repository.', 'danger')
        return redirect(url_for('repository'))

    kode = request.form.get('kode_training', '').strip()
    nama = request.form.get('nama_training', '').strip()
    fungsi = request.form.get('fungsi', '-').strip() or '-'
    id_fungsi = request.form.get('id_fungsi', '-').strip() or '-'
    level_posisi = request.form.get('level_posisi', '-').strip() or '-'
    id_level_posisi = request.form.get('id_level_posisi', '-').strip() or '-'
    level_training = request.form.get('level_training', '-').strip() or '-'
    id_level_training = request.form.get('id_level_training', '-').strip() or '-'
    competency = request.form.get('competency', '-').strip() or '-'
    id_competency_level = request.form.get('id_competency_level', '-').strip() or '-'
    penyelenggara = request.form.get('penyelenggara', '-').strip() or '-'
    lokasi = request.form.get('lokasi', '-').strip() or '-'

    redirect_to = request.form.get('redirect_to', 'repository')

    conn = get_db_connection()
    if conn:
        init_tables(conn)
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT kode_training FROM master_repository WHERE kode_training = %s", (kode,))
            if cursor.fetchone():
                flash(f'Gagal menyimpan: Kode Training "{kode}" sudah terdaftar!', 'warning')
                return redirect(url_for(redirect_to))

            sql = """
                INSERT INTO master_repository
                (kode_training, nama_training, fungsi, id_fungsi, level_posisi, id_level_posisi, level_training, id_level_training, competency, id_competency_level, penyelenggara, lokasi)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """
            cursor.execute(
                sql,
                (kode, nama, fungsi, id_fungsi, level_posisi, id_level_posisi, level_training, id_level_training, competency, id_competency_level, penyelenggara, lokasi)
            )
            conn.commit()
            flash(f'Master Training Baru ({kode} - {nama}) berhasil disimpan!', 'success')
        except Exception as e:
            conn.rollback()
            flash(f'Gagal menyimpan Master Repository: {str(e)}', 'danger')
        finally:
            cursor.close()
            conn.close()

    return redirect(url_for(redirect_to))


@app.route('/add_training', methods=['POST'])
def add_training():
    if 'username' not in session or not is_admin():
        flash('Akses ditolak! Hanya Admin yang dapat menambah Batch COE.', 'danger')
        return redirect(url_for('dashboard'))

    kode = request.form.get('kode_training', '').strip()
    rencana_mulai = request.form.get('rencana_mulai', '-').strip() or '-'
    rencana_selesai = request.form.get('rencana_selesai', '-').strip() or '-'
    partisipan = request.form.get('partisipan', '0').strip()
    penyelenggara_input = request.form.get('penyelenggara', '').strip()
    lokasi_input = request.form.get('lokasi', '').strip()
    pic = request.form.get('pic', '-').strip() or '-'
    biaya = request.form.get('biaya', '0').strip() or '0'

    conn = get_db_connection()
    if conn:
        init_tables(conn)
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM master_repository WHERE kode_training = %s LIMIT 1", (kode,))
            master = cursor.fetchone()

            if master:
                nama = master.get('nama_training', '-')
                fungsi = master.get('fungsi', '-')
                level_posisi = master.get('level_posisi', '-')
                level_training = master.get('level_training', '-')
                competency = master.get('competency', '-')
                id_comp = master.get('id_competency_level', '-')
                penyelenggara = penyelenggara_input or master.get('penyelenggara') or '-'
                lokasi = lokasi_input or master.get('lokasi') or '-'
            else:
                cursor.execute("SELECT * FROM list_training WHERE kode_training = %s LIMIT 1", (kode,))
                master = cursor.fetchone() or {}
                nama = master.get('nama_training') or master.get('nama') or '-'
                fungsi = master.get('fungsi') or '-'
                level_posisi = master.get('level_posisi') or '-'
                level_training = master.get('level_training') or '-'
                competency = master.get('competency') or '-'
                id_comp = master.get('id_comp') or '-'
                penyelenggara = penyelenggara_input or master.get('penyelenggara') or '-'
                lokasi = lokasi_input or master.get('lokasi') or '-'

            cursor.execute("SELECT MAX(CAST(`no` AS UNSIGNED)) as max_no FROM list_training")
            row_no = cursor.fetchone()
            next_no = (row_no['max_no'] + 1) if (row_no and row_no.get('max_no')) else 1

            cursor.execute("SELECT COUNT(*) as total FROM list_training WHERE kode_training = %s", (kode,))
            count_res = cursor.fetchone()
            batch_code = f"B{(count_res['total'] + 1):03d}" if count_res else "B001"

            sql = """
                INSERT INTO list_training
                (`no`, kode_training, nama_training, nama, fungsi, level_posisi, level_training, competency, id_comp, BATCH, STATUS_COE, rencana_mulai, rencana_selesai, partisipan, penyelenggara, lokasi, PIC, status_planning, biaya)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'Pending', %s, %s, %s, %s, %s, %s, 'Belum Realisasi', %s)
            """
            cursor.execute(
                sql,
                (next_no, kode, nama, nama, fungsi, level_posisi, level_training, competency, id_comp, batch_code, rencana_mulai, rencana_selesai, partisipan, penyelenggara, lokasi, pic, biaya)
            )
            conn.commit()
            flash('Penjadwalan Batch COE Baru berhasil ditambahkan!', 'success')
        except Exception as e:
            conn.rollback()
            flash(f'ERROR DATABASE: {str(e)}', 'danger')
        finally:
            cursor.close()
            conn.close()

    return redirect(url_for('dashboard'))


@app.route('/edit_training/<int:id>', methods=['POST'])
def edit_training(id):
    if 'username' not in session or not is_admin():
        flash('Akses ditolak! Hanya Admin yang dapat mengubah jadwal.', 'danger')
        return redirect(url_for('dashboard'))

    rencana_mulai = request.form.get('rencana_mulai', '').strip() or '-'
    rencana_selesai = request.form.get('rencana_selesai', '').strip() or '-'
    realisasi_mulai = request.form.get('realisasi_mulai', '').strip() or '-'
    realisasi_selesai = request.form.get('realisasi_selesai', '').strip() or '-'
    status_coe = request.form.get('status_coe', 'Pending')
    penyelenggara = request.form.get('penyelenggara', '').strip() or '-'
    lokasi = request.form.get('lokasi', '').strip() or '-'
    pic = request.form.get('pic', '').strip() or '-'
    biaya = request.form.get('biaya', '0').strip() or '0'

    if realisasi_mulai != '-' and realisasi_mulai != '':
        if realisasi_mulai == rencana_mulai:
            status_planning = 'Sesuai'
        else:
            status_planning = 'Tidak Sesuai (Rescheduled)'
    else:
        status_planning = 'Belum Realisasi'

    conn = get_db_connection()
    if conn:
        init_tables(conn)
        cursor = conn.cursor()
        try:
            cursor.execute("""
                UPDATE list_training
                SET rencana_mulai=%s, rencana_selesai=%s, realisasi_mulai=%s, realisasi_selesai=%s, STATUS_COE=%s, status_planning=%s, penyelenggara=%s, lokasi=%s, PIC=%s, biaya=%s
                WHERE id=%s
            """, (rencana_mulai, rencana_selesai, realisasi_mulai, realisasi_selesai, status_coe, status_planning, penyelenggara, lokasi, pic, biaya, id))
            conn.commit()
            sync_completed_trainings_to_history(conn)
            flash('Perubahan jadwal, penyelenggara, lokasi & biaya berhasil disimpan!', 'success')
        except Exception as e:
            conn.rollback()
            flash(f'Gagal memperbarui jadwal: {str(e)}', 'danger')
        finally:
            cursor.close()
            conn.close()

    return redirect(url_for('dashboard'))


@app.route('/delete_training/<int:id>', methods=['POST'])
def delete_training(id):
    if 'username' not in session or not is_admin():
        flash('Akses ditolak! Hanya Admin yang dapat menghapus data.', 'danger')
        return redirect(url_for('dashboard'))

    conn = get_db_connection()
    if conn:
        cursor = conn.cursor()
        try:
            cursor.execute("DELETE FROM list_training WHERE id=%s", (id,))
            conn.commit()
            flash('Data training berhasil dihapus!', 'danger')
        except Exception as e:
            flash(f'Error Delete: {str(e)}', 'danger')
        finally:
            cursor.close()
            conn.close()
    return redirect(url_for('dashboard'))


@app.route('/history')
def history():
    if 'username' not in session:
        return redirect(url_for('login'))

    admin_mode = is_admin()
    identity = _get_current_user_identity()
    history_rows = []

    conn = get_db_connection()
    if conn:
        init_tables(conn)
        if admin_mode:
            sync_completed_trainings_to_history(conn)
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM training_history ORDER BY id DESC")
            all_rows = cursor.fetchall()
            if admin_mode:
                history_rows = all_rows
            else:
                matched = [r for r in all_rows if _row_belongs_to_user(r, identity)]
                if not matched:
                    matched = [
                        r for r in all_rows
                        if 'haikal' in str(r.get('nama') or '').lower()
                        or 'haikal' in str(r.get('owner_username') or '').lower()
                    ]
                history_rows = matched[:1]
        except Exception as e:
            print(f"Error fetching history: {e}")
        finally:
            cursor.close()
            conn.close()

    return render_template(
        'history.html',
        username=session.get('user_name', 'Haikal Kent'),
        user_nrp=identity['nrp'],
        history_rows=history_rows,
        is_admin=admin_mode
    )


@app.route('/history/add', methods=['POST'])
def add_user_history():
    if 'username' not in session:
        return redirect(url_for('login'))

    if is_admin():
        flash('Role HC ADMIN hanya melihat rekap history.', 'warning')
        return redirect(url_for('history'))

    identity = _get_current_user_identity()
    nrp_input = request.form.get('nrp', '').strip() or identity['nrp']
    nama_val = identity['display_name'] or identity['username']
    fungsi_val = request.form.get('fungsi', '-').strip() or '-'
    penyelenggara_val = request.form.get('penyelenggara', '-').strip() or '-'
    lokasi_val = request.form.get('lokasi', '-').strip() or '-'
    pelatihan_val = request.form.get('pelatihan', '').strip()

    if not pelatihan_val:
        flash('Nama pelatihan wajib diisi.', 'warning')
        return redirect(url_for('history'))

    conn = get_db_connection()
    if conn:
        init_tables(conn)
        cursor = conn.cursor()
        try:
            cursor.execute("""
                INSERT INTO training_history
                (owner_username, nrp, nama, fungsi, penyelenggara, lokasi, pelatihan)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (identity['username'], nrp_input, nama_val, fungsi_val, penyelenggara_val, lokasi_val, pelatihan_val))
            conn.commit()
            flash('History pelatihan Anda berhasil disimpan.', 'success')
        except Exception as e:
            conn.rollback()
            flash(f'Gagal menyimpan history: {str(e)}', 'danger')
        finally:
            cursor.close()
            conn.close()

    return redirect(url_for('history'))


@app.route('/history/edit/<int:id>', methods=['POST'])
def edit_history(id):
    if 'username' not in session:
        return redirect(url_for('login'))

    if is_admin():
        flash('Akses ditolak! HC ADMIN tidak dapat mengedit data history.', 'danger')
        return redirect(url_for('history'))

    nrp = request.form.get('nrp', '').strip()
    fungsi = request.form.get('fungsi', '-').strip() or '-'
    penyelenggara = request.form.get('penyelenggara', '-').strip() or '-'
    lokasi = request.form.get('lokasi', '-').strip() or '-'
    pelatihan = request.form.get('pelatihan', '').strip()

    conn = get_db_connection()
    if conn:
        init_tables(conn)
        cursor = conn.cursor()
        try:
            cursor.execute("""
                UPDATE training_history
                SET nrp=%s, fungsi=%s, penyelenggara=%s, lokasi=%s, pelatihan=%s
                WHERE id=%s
            """, (nrp, fungsi, penyelenggara, lokasi, pelatihan, id))
            conn.commit()
            flash('Data history pelatihan berhasil diperbarui.', 'success')
        except Exception as e:
            conn.rollback()
            flash(f'Gagal mengedit history: {str(e)}', 'danger')
        finally:
            cursor.close()
            conn.close()

    return redirect(url_for('history'))


@app.route('/history/delete/<int:id>', methods=['POST'])
def delete_history(id):
    if 'username' not in session:
        return redirect(url_for('login'))

    if is_admin():
        flash('Akses ditolak! HC ADMIN tidak dapat menghapus data history.', 'danger')
        return redirect(url_for('history'))

    conn = get_db_connection()
    if conn:
        init_tables(conn)
        cursor = conn.cursor()
        try:
            cursor.execute("DELETE FROM training_history WHERE id=%s", (id,))
            conn.commit()
            flash('Data history pelatihan berhasil dihapus.', 'success')
        except Exception as e:
            conn.rollback()
            flash(f'Gagal menghapus history: {str(e)}', 'danger')
        finally:
            cursor.close()
            conn.close()

    return redirect(url_for('history'))


@app.route('/eki')
def eki():
    if 'username' not in session:
        return redirect(url_for('login'))

    eki_rows = []
    conn = get_db_connection()
    if conn:
        init_tables(conn)
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM eki_evaluations ORDER BY id DESC")
            eki_rows = cursor.fetchall()
        except Exception as e:
            print(f"Error fetching EKI data: {e}")
        finally:
            cursor.close()
            conn.close()

    return render_template(
        'eki.html',
        username=session.get('user_name', 'Haikal Kent'),
        eki_rows=eki_rows,
        is_admin=is_admin()
    )


@app.route('/eki/add', methods=['POST'])
def add_eki():
    if 'username' not in session or not is_admin():
        flash('Akses ditolak! Hanya Admin yang dapat menambah data EKI.', 'danger')
        return redirect(url_for('eki'))

    nrp = request.form.get('nrp', '').strip()
    nama = request.form.get('nama', '').strip()
    fungsi = request.form.get('fungsi', '-').strip() or '-'
    periode = request.form.get('periode', '2026').strip() or '2026'
    indikator_eki = request.form.get('indikator_eki', '-').strip() or '-'
    capaian_predikat = request.form.get('capaian_predikat', 'On Track').strip() or 'On Track'
    rekomendasi_training = request.form.get('rekomendasi_training', '-').strip() or '-'

    conn = get_db_connection()
    if conn:
        init_tables(conn)
        cursor = conn.cursor()
        try:
            cursor.execute("""
                INSERT INTO eki_evaluations
                (nrp, nama, fungsi, periode, indikator_eki, capaian_predikat, rekomendasi_training)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (nrp, nama, fungsi, periode, indikator_eki, capaian_predikat, rekomendasi_training))
            conn.commit()
            flash('Data evaluasi EKI berhasil ditambahkan.', 'success')
        except Exception as e:
            conn.rollback()
            flash(f'Gagal menambah data EKI: {str(e)}', 'danger')
        finally:
            cursor.close()
            conn.close()

    return redirect(url_for('eki'))


@app.route('/eki/edit/<int:id>', methods=['POST'])
def edit_eki(id):
    if 'username' not in session or not is_admin():
        flash('Akses ditolak! Hanya Admin yang dapat mengubah data EKI.', 'danger')
        return redirect(url_for('eki'))

    nrp = request.form.get('nrp', '').strip()
    nama = request.form.get('nama', '').strip()
    fungsi = request.form.get('fungsi', '-').strip() or '-'
    periode = request.form.get('periode', '2026').strip() or '2026'
    indikator_eki = request.form.get('indikator_eki', '-').strip() or '-'
    capaian_predikat = request.form.get('capaian_predikat', 'On Track').strip() or 'On Track'
    rekomendasi_training = request.form.get('rekomendasi_training', '-').strip() or '-'

    conn = get_db_connection()
    if conn:
        init_tables(conn)
        cursor = conn.cursor()
        try:
            cursor.execute("""
                UPDATE eki_evaluations
                SET nrp=%s, nama=%s, fungsi=%s, periode=%s, indikator_eki=%s, capaian_predikat=%s, rekomendasi_training=%s
                WHERE id=%s
            """, (nrp, nama, fungsi, periode, indikator_eki, capaian_predikat, rekomendasi_training, id))
            conn.commit()
            flash('Data evaluasi EKI berhasil diperbarui.', 'success')
        except Exception as e:
            conn.rollback()
            flash(f'Gagal mengubah data EKI: {str(e)}', 'danger')
        finally:
            cursor.close()
            conn.close()

    return redirect(url_for('eki'))


@app.route('/eki/delete/<int:id>', methods=['POST'])
def delete_eki(id):
    if 'username' not in session or not is_admin():
        flash('Akses ditolak! Hanya Admin yang dapat menghapus data EKI.', 'danger')
        return redirect(url_for('eki'))

    conn = get_db_connection()
    if conn:
        init_tables(conn)
        cursor = conn.cursor()
        try:
            cursor.execute("DELETE FROM eki_evaluations WHERE id=%s", (id,))
            conn.commit()
            flash('Data evaluasi EKI berhasil dihapus.', 'success')
        except Exception as e:
            conn.rollback()
            flash(f'Gagal menghapus data EKI: {str(e)}', 'danger')
        finally:
            cursor.close()
            conn.close()

    return redirect(url_for('eki'))


@app.route('/one-sheet-profile')
def one_sheet_profile():
    if 'username' not in session:
        return redirect(url_for('login'))
    return render_template(
        'module_placeholder.html',
        username=session.get('user_name', 'Haikal Kent'),
        page_title='One Sheet Profile',
        page_subtitle='Profil Ringkas Karyawan',
        active_menu='one_sheet_profile'
    )


@app.route('/idp')
def idp():
    if 'username' not in session:
        return redirect(url_for('login'))
    return render_template(
        'module_placeholder.html',
        username=session.get('user_name', 'Haikal Kent'),
        page_title='IDP',
        page_subtitle='Individual Development Plan',
        active_menu='idp'
    )


@app.route('/master-setup')
def master_setup():
    if 'username' not in session:
        return redirect(url_for('login'))
    return render_template(
        'module_placeholder.html',
        username=session.get('user_name', 'Haikal Kent'),
        page_title='Master & Set Up',
        page_subtitle='Pengaturan Data Master Sistem IPD',
        active_menu='master_setup'
    )


@app.route('/coe')
def coe():
    if 'username' not in session:
        return redirect(url_for('login'))

    batches = []
    conn = get_db_connection()
    if conn:
        init_tables(conn)
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM list_training ORDER BY id DESC")
            batches = cursor.fetchall()
        except Exception as e:
            print(f"Error fetching COE batches: {e}")
        finally:
            cursor.close()
            conn.close()

    return render_template(
        'coe.html',
        username=session.get('user_name', 'Haikal Kent'),
        batches=batches,
        is_admin=is_admin()
    )


@app.route('/competency-directory')
def competency_directory():
    if 'username' not in session:
        return redirect(url_for('login'))
    return render_template(
        'module_placeholder.html',
        username=session.get('user_name', 'Haikal Kent'),
        page_title='Competency Directory',
        page_subtitle='Kamus Kompetensi Perusahaan',
        active_menu='competency_directory'
    )


@app.route('/competency-matrix')
def competency_matrix():
    if 'username' not in session:
        return redirect(url_for('login'))
    return render_template(
        'module_placeholder.html',
        username=session.get('user_name', 'Haikal Kent'),
        page_title='Competency Matrix',
        page_subtitle='Matriks Kompetensi per Jabatan & Level',
        active_menu='competency_matrix'
    )


@app.route('/resume-coe')
def resume_coe():
    if 'username' not in session:
        return redirect(url_for('login'))

    selected_year = (request.args.get('year') or '2026').strip()
    years_set = {'2025', '2026', '2027'}
    matrix_map = {}

    conn = get_db_connection()
    if conn:
        try:
            init_tables(conn)
        except Exception as e:
            print(f"init_tables warning on resume_coe: {e}")

        cursor = conn.cursor(dictionary=True)
        try:
            try:
                cursor.execute("SELECT * FROM master_repository")
                for m in cursor.fetchall():
                    t_name = str(
                        m.get('nama_training')
                        or m.get('nama')
                        or m.get('kode_training')
                        or ''
                    ).strip()
                    if t_name and t_name != '-':
                        matrix_map.setdefault(t_name, [0] * 12)
            except Exception as e:
                print(f"master_repository read warning: {e}")

            cursor.execute("SELECT * FROM list_training")
            rows = cursor.fetchall()

            for r in rows:
                yr, mo = _extract_year_month(r)
                if yr:
                    years_set.add(yr)

                t_name = str(
                    r.get('nama_training')
                    or r.get('nama')
                    or r.get('kode_training')
                    or ''
                ).strip()
                if not t_name or t_name == '-':
                    continue

                matrix_map.setdefault(t_name, [0] * 12)

                effective_year = yr or '2026'
                if effective_year == selected_year and mo and 1 <= mo <= 12:
                    raw_part = (
                        r.get('partisipan')
                        or r.get('PARTISIPAN')
                        or r.get('jumlah_peserta')
                        or r.get('peserta')
                    )
                    try:
                        qty = int(float(str(raw_part).strip())) if raw_part not in [None, '', '-'] else 1
                    except Exception:
                        qty = 1
                    matrix_map[t_name][mo - 1] += max(qty, 0)
        except Exception as e:
            print(f"Error building resume COE: {e}")
        finally:
            try:
                cursor.close()
                conn.close()
            except Exception:
                pass

    if selected_year not in years_set:
        years_set.add(selected_year)

    available_years = sorted(years_set, reverse=True)
    resume_rows = [
        {'nama_training': name, 'months': counts}
        for name, counts in sorted(matrix_map.items(), key=lambda item: item[0].lower())
    ]

    try:
        return render_template(
            'resume_coe.html',
            username=session.get('user_name', 'Haikal Kent'),
            is_admin=is_admin(),
            selected_year=selected_year,
            available_years=available_years,
            resume_rows=resume_rows
        )
    except Exception as e:
        print(f"Template render error on resume_coe: {e}")
        return f"<h3>Error rendering resume_coe.html</h3><pre>{e}</pre>", 500


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


if __name__ == '__main__':
    port = int(os.getenv('PORT', 5001))
    app.run(host='0.0.0.0', port=port)
