/// A model site, shown as it is in a web view.
class Site {
  const Site(this.name, this.address);

  final String name;
  final String address;

  Uri get url => Uri.parse(address);
}

const sites = [
  Site('Yeggi', 'https://m.yeggi.com'),
  Site('Printables', 'https://www.printables.com'),
  Site('MakerWorld', 'https://makerworld.com'),
  Site('Thingiverse', 'https://www.thingiverse.com'),
  Site('Cults', 'https://cults3d.com'),
];

/// Links that would start other apps or read files stay shut.
bool mayNavigate(Uri url) =>
    const {'http', 'https', 'about', 'blob', 'data'}.contains(url.scheme);
