import io
import os
from flask import Flask, render_template, request, redirect, url_for, flash, session
from werkzeug.security import check_password_hash
import mysql.connector
import openpyxl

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
    """Menyinkronkan data training yang sudah selesai ke tabel history dengan NRP & NAMA kosong."""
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

    # Coba ambil NRP atau nama lengkap dari tabel users jika tersedia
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
            # Ambil kata pertama nama depan (misal "Haikal Kent" -> "haikal")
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
                history_rows = [r for r in all_rows if _row_belongs_to_user(r, identity)]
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
    """Memungkinkan role USER mengunggah/menambahkan history pelatihan milik dirinya sendiri."""
    if 'username' not in session:
        return redirect(url_for('login'))

    if is_admin():
        flash('Role HC ADMIN tidak melakukan edit/hapus/input manual baris history pelatihan yang telah dilakukan.', 'warning')
        return redirect(url_for('history'))

    identity = _get_current_user_identity()
    nrp_input = request.form.get('nrp', '').strip() or identity['nrp']
    nama_val = identity['display_name'] or identity['username']
    fungsi_val = request.form.get('fungsi', '-').strip() or '-'
    penyelenggara_val = request.form.get('penyelenggara', '-').strip() or '-'
    lokasi_val = request.form.get('lokasi', '-').strip() or '-'
    pelatihan_val = request.form.get('pelatihan', '').strip()

    if not pelatihan_val:
        flash('Nama pelatihan wajib diisi sebelum mengunggah history.', 'warning')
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
            flash('History pelatihan Anda berhasil diunggah!', 'success')
        except Exception as e:
            conn.rollback()
            flash(f'Gagal mengunggah history pelatihan: {str(e)}', 'danger')
        finally:
            cursor.close()
            conn.close()

    return redirect(url_for('history'))


@app.route('/history/edit/<int:id>', methods=['POST'])
def edit_history(id):
    # Sesuai revisi penguji: HC ADMIN tidak dapat mengedit data pelatihan yang telah dilakukan
    flash('Akses ditolak! Data pelatihan pada Training History tidak dapat diedit.', 'danger')
    return redirect(url_for('history'))


@app.route('/history/delete/<int:id>', methods=['POST'])
def delete_history(id):
    # Sesuai revisi penguji: HC ADMIN tidak dapat menghapus data pelatihan yang telah dilakukan
    flash('Akses ditolak! Data pelatihan pada Training History tidak dapat dihapus.', 'danger')
    return redirect(url_for('history'))


@app.route('/history/upload-excel', methods=['POST'])
def upload_history_excel():
    if 'username' not in session:
        return redirect(url_for('login'))

    file = request.files.get('excel_file')
    if not file or not file.filename:
        flash('Pilih file Excel (.xlsx) terlebih dahulu.', 'warning')
        return redirect(url_for('history'))

    admin_mode = is_admin()
    identity = _get_current_user_identity()

    conn = get_db_connection()
    if not conn:
        flash('Koneksi database gagal.', 'danger')
        return redirect(url_for('history'))

    init_tables(conn)
    cursor = conn.cursor()
    inserted_count = 0
    try:
        wb = openpyxl.load_workbook(io.BytesIO(file.read()), data_only=True)
        ws = wb.active

        rows_iter = ws.iter_rows(values_only=True)
        header_row = next(rows_iter, None)
        if not header_row:
            flash('File Excel kosong.', 'warning')
            return redirect(url_for('history'))

        headers = [str(h or '').strip().lower() for h in header_row]

        def find_col(*candidates):
            for idx, h in enumerate(headers):
                for c in candidates:
                    if c in h:
                        return idx
            return None

        idx_nrp = find_col('nrp', 'nip')
        idx_nama = find_col('nama', 'peserta', 'name')
        idx_fungsi = find_col('fungsi', 'departemen', 'dept', 'divisi')
        idx_penyelenggara = find_col('penyelenggara', 'provider', 'vendor')
        idx_lokasi = find_col('lokasi', 'location', 'site')
        idx_pelatihan = find_col('pelatihan', 'training', 'judul', 'course')

        for r in rows_iter:
            if not r or all(v is None or str(v).strip() == '' for v in r):
                continue

            def get_val(idx, default=''):
                if idx is None or idx >= len(r) or r[idx] is None:
                    return default
                return str(r[idx]).strip()

            fungsi_val = get_val(idx_fungsi, '-') or '-'
            penyelenggara_val = get_val(idx_penyelenggara, '-') or '-'
            lokasi_val = get_val(idx_lokasi, '-') or '-'
            pelatihan_val = get_val(idx_pelatihan, '-') or '-'

            if admin_mode:
                nrp_val = get_val(idx_nrp, '')
                nama_val = get_val(idx_nama, '')
                owner_val = ''
            else:
                # Untuk USER, history otomatis dicatat atas nama/akun user yang login
                nrp_val = identity['nrp'] or get_val(idx_nrp, '')
                nama_val = identity['display_name'] or identity['username']
                owner_val = identity['username']

            cursor.execute("""
                INSERT INTO training_history
                (owner_username, nrp, nama, fungsi, penyelenggara, lokasi, pelatihan)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (owner_val, nrp_val, nama_val, fungsi_val, penyelenggara_val, lokasi_val, pelatihan_val))
            inserted_count += 1

        conn.commit()
        flash(f'{inserted_count} baris data berhasil diunggah ke Training History.', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Gagal memproses file Excel: {str(e)}', 'danger')
    finally:
        cursor.close()
        conn.close()

    return redirect(url_for('history'))


@app.route('/history/delete-duplicate', methods=['POST'])
def delete_duplicate_history():
    if 'username' not in session or not is_admin():
        flash('Akses ditolak! Hanya Admin yang dapat menghapus data duplikat.', 'danger')
        return redirect(url_for('history'))

    conn = get_db_connection()
    if not conn:
        flash('Koneksi database gagal.', 'danger')
        return redirect(url_for('history'))

    init_tables(conn)
    cursor = conn.cursor(dictionary=True)
    deleted_count = 0
    try:
        cursor.execute("""
            SELECT id,
                   LOWER(TRIM(COALESCE(nrp, ''))) AS k_nrp,
                   LOWER(TRIM(COALESCE(nama, ''))) AS k_nama,
                   LOWER(TRIM(COALESCE(fungsi, ''))) AS k_fungsi,
                   LOWER(TRIM(COALESCE(penyelenggara, ''))) AS k_penyelenggara,
                   LOWER(TRIM(COALESCE(lokasi, ''))) AS k_lokasi,
                   LOWER(TRIM(COALESCE(pelatihan, ''))) AS k_pelatihan
            FROM training_history
            ORDER BY id ASC
        """)
        all_rows = cursor.fetchall()
        seen_keys = set()
        ids_to_delete = []

        for row in all_rows:
            key = (
                row['k_nrp'],
                row['k_nama'],
                row['k_fungsi'],
                row['k_penyelenggara'],
                row['k_lokasi'],
                row['k_pelatihan']
            )
            if key in seen_keys:
                ids_to_delete.append(row['id'])
            else:
                seen_keys.add(key)

        if ids_to_delete:
            placeholders = ','.join(['%s'] * len(ids_to_delete))
            del_cursor = conn.cursor()
            del_cursor.execute(f"DELETE FROM training_history WHERE id IN ({placeholders})", tuple(ids_to_delete))
            deleted_count = del_cursor.rowcount
            del_cursor.close()
            conn.commit()

        flash(f'Delete Duplicate selesai: {deleted_count} baris duplikat dihapus.', 'info')
    except Exception as e:
        conn.rollback()
        flash(f'Gagal menghapus data duplikat: {str(e)}', 'danger')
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
    return render_template(
        'module_placeholder.html',
        username=session.get('user_name', 'Haikal Kent'),
        page_title='Resume COE',
        page_subtitle='Ringkasan Anggaran & Realisasi COE',
        active_menu='resume_coe'
    )


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


if __name__ == '__main__':
    port = int(os.getenv('PORT', 5001))
    app.run(host='0.0.0.0', port=port)
