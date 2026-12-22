const {app,BrowserWindow}=require('electron')
const {url}=require('./config.json')
app.whenReady().then(()=>new BrowserWindow({width:1200,height:800,autoHideMenuBar:true}).loadURL(url))
app.on('window-all-closed',()=>app.quit())
